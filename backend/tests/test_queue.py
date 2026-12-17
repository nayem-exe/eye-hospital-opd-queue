"""Automated pytest suite covering priority computation, token creation,
duplicate booking prevention, invalid status transitions, call-next transactions,
and wait-time estimation.

Running unit & API tests (no MySQL required):
    cd backend && uv run pytest -v

Running against a real MySQL 8.x test database (`hospital_opd_test`):
    RUN_MYSQL_TESTS=1 DB_NAME=hospital_opd_test uv run pytest -v -m mysql
"""

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
import os
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.schemas import TokenStatus, VisitType
from app.services import queue_service


# ---------------------------------------------------------------------------
# In-Memory Relational Store & Fake Cursor (mirrors SQL queries in queue_service)
# ---------------------------------------------------------------------------
class InMemoryOPDStore:
    """Lightweight relational store that executes queue_service SQL patterns accurately."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.doctors: dict[int, dict[str, Any]] = {
            1: {
                "id": 1,
                "name": "Dr. Ayesha Rahman",
                "department": "Cataract & Anterior Segment",
                "dept_code": "CAT",
                "room_number": "EYE-101",
                "avg_consult_mins": 12,
                "daily_capacity": 30,
                "is_available": True,
            },
            2: {
                "id": 2,
                "name": "Dr. Tariq Hasan",
                "department": "Retina & Vitreous",
                "dept_code": "RET",
                "room_number": "EYE-201",
                "avg_consult_mins": 10,
                "daily_capacity": 2,  # Low capacity for easy capacity-limit testing
                "is_available": True,
            },
            3: {
                "id": 3,
                "name": "Dr. Nusrat Jahan",
                "department": "Glaucoma Clinic",
                "dept_code": "GLC",
                "room_number": "EYE-202",
                "avg_consult_mins": 15,
                "daily_capacity": 25,
                "is_available": False,
            },
        }
        self.patients: dict[int, dict[str, Any]] = {}
        self.appointments: dict[int, dict[str, Any]] = {}
        self.counters: dict[tuple[date, str], int] = {}
        self.queue_tokens: dict[int, dict[str, Any]] = {}
        self._seq = {"patient": 0, "appointment": 0, "token": 0}
        self.commits = 0
        self.rollbacks = 0


class FakeMySQLCursor:
    """Minimal dictionary cursor matching queue_service.py parameterized SQL statements."""

    def __init__(self, store: InMemoryOPDStore) -> None:
        self.store = store
        self.lastrowid: int = 0
        self._rows: list[dict[str, Any]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        normalized = " ".join(sql.strip().split())
        self._rows = []

        # 1. Doctors list with LEFT JOIN & GROUP BY
        if "FROM doctors d LEFT JOIN queue_tokens qt" in normalized:
            q_date = params[0]
            dept_filter = params[1].lower() if len(params) > 1 else None
            results = []
            for doc in sorted(self.store.doctors.values(), key=lambda x: (x["department"], x["id"])):
                if dept_filter and doc["department"].lower() != dept_filter:
                    continue
                tokens = [
                    t
                    for t in self.store.queue_tokens.values()
                    if t["doctor_id"] == doc["id"] and t["queue_date"] == q_date
                ]
                results.append(
                    {
                        **doc,
                        "waiting_count": sum(1 for t in tokens if t["status"] == "WAITING"),
                        "calling_count": sum(1 for t in tokens if t["status"] == "CALLING"),
                        "completed_count": sum(1 for t in tokens if t["status"] == "COMPLETED"),
                    }
                )
            self._rows = results
            return

        # 2. Doctor lookup / lock
        if normalized.startswith("SELECT") and "FROM doctors" in normalized and "WHERE id = %s" in normalized:
            doc = self.store.doctors.get(params[0])
            self._rows = [dict(doc)] if doc else []
            return

        if normalized.startswith("UPDATE doctors SET is_available = %s WHERE id = %s"):
            is_avail, doc_id = params
            if doc_id in self.store.doctors:
                self.store.doctors[doc_id]["is_available"] = bool(is_avail)
            return

        # 3. Patient upsert & select
        if normalized.startswith("INSERT INTO patients"):
            full_name, phone, age, gender = params
            existing = next((p for p in self.store.patients.values() if p["phone"] == phone), None)
            if existing:
                existing["full_name"] = full_name
                existing["age"] = age
                existing["gender"] = gender
                self.lastrowid = existing["id"]
            else:
                self.store._seq["patient"] += 1
                pid = self.store._seq["patient"]
                self.store.patients[pid] = {
                    "id": pid,
                    "full_name": full_name,
                    "phone": phone,
                    "age": age,
                    "gender": gender,
                }
                self.lastrowid = pid
            return

        if normalized == "SELECT id FROM patients WHERE phone = %s":
            phone = params[0]
            p = next((pt for pt in self.store.patients.values() if pt["phone"] == phone), None)
            self._rows = [{"id": p["id"]}] if p else []
            return

        # 4. Daily token counter
        if normalized.startswith("INSERT IGNORE INTO daily_token_counters"):
            q_date, dept_code = params
            self.store.counters.setdefault((q_date, dept_code), 0)
            return

        if normalized.startswith("SELECT last_seq FROM daily_token_counters"):
            q_date, dept_code = params
            seq = self.store.counters.get((q_date, dept_code), 0)
            self._rows = [{"last_seq": seq}]
            return

        if normalized.startswith("UPDATE daily_token_counters SET last_seq = %s"):
            seq, q_date, dept_code = params
            self.store.counters[(q_date, dept_code)] = int(seq)
            return

        # 5. Appointments queries
        if "SELECT COUNT(*) AS booked_count FROM appointments" in normalized:
            doc_id, appt_date = params
            count = sum(
                1
                for a in self.store.appointments.values()
                if a["doctor_id"] == doc_id
                and a["appointment_date"] == appt_date
                and a["status"] in ("BOOKED", "CHECKED_IN")
            )
            self._rows = [{"booked_count": count}]
            return

        if normalized.startswith("SELECT id, patient_id FROM appointments WHERE doctor_id = %s"):
            doc_id, appt_date, slot_str = params
            found = [
                {"id": a["id"], "patient_id": a["patient_id"]}
                for a in self.store.appointments.values()
                if a["doctor_id"] == doc_id
                and a["appointment_date"] == appt_date
                and a["slot_time"] == slot_str
                and a["status"] in ("BOOKED", "CHECKED_IN")
            ]
            self._rows = found[:1]
            return

        if normalized.startswith("INSERT INTO appointments"):
            booking_code, patient_id, doctor_id, appt_date, slot_str, reason = params
            self.store._seq["appointment"] += 1
            aid = self.store._seq["appointment"]
            self.store.appointments[aid] = {
                "id": aid,
                "booking_code": booking_code,
                "patient_id": patient_id,
                "doctor_id": doctor_id,
                "appointment_date": appt_date,
                "slot_time": slot_str,
                "reason": reason,
                "status": "BOOKED",
                "created_at": datetime.now(),
            }
            self.lastrowid = aid
            return

        if "FROM appointments a INNER JOIN doctors d" in normalized:
            if "WHERE a.id = %s" in normalized:
                appt = self.store.appointments.get(params[0])
                self._rows = [self._hydrate_appointment(appt)] if appt else []
                return
            # Filtered list
            rows = [self._hydrate_appointment(a) for a in self.store.appointments.values()]
            self._rows = rows
            return

        if normalized.startswith("SELECT id, status FROM appointments WHERE id = %s"):
            appt = self.store.appointments.get(params[0])
            self._rows = [{"id": appt["id"], "status": appt["status"]}] if appt else []
            return

        if normalized.startswith("UPDATE appointments SET status = 'CANCELLED' WHERE id = %s"):
            aid = params[0]
            if aid in self.store.appointments:
                self.store.appointments[aid]["status"] = "CANCELLED"
            return

        if normalized.startswith("UPDATE appointments SET status = 'CHECKED_IN' WHERE id = %s"):
            aid = params[0]
            if aid in self.store.appointments:
                self.store.appointments[aid]["status"] = "CHECKED_IN"
            return

        # 6. Queue tokens queries
        if "SELECT COUNT(*) AS issued_today FROM queue_tokens" in normalized:
            doc_id, q_date = params
            count = sum(
                1
                for t in self.store.queue_tokens.values()
                if t["doctor_id"] == doc_id and t["queue_date"] == q_date and t["status"] != "SKIPPED"
            )
            self._rows = [{"issued_today": count}]
            return

        if normalized.startswith("SELECT token_code FROM queue_tokens WHERE patient_id = %s"):
            pid, doc_id, q_date = params
            found = [
                {"token_code": t["token_code"]}
                for t in self.store.queue_tokens.values()
                if t["patient_id"] == pid
                and t["doctor_id"] == doc_id
                and t["queue_date"] == q_date
                and t["status"] in ("WAITING", "CALLING")
            ]
            self._rows = found[:1]
            return

        if normalized.startswith("INSERT INTO queue_tokens"):
            (
                q_date,
                dept_code,
                token_number,
                token_code,
                doctor_id,
                patient_id,
                *rest,
            ) = params
            if "appointment_id, visit_type" in normalized and "VALUES (%s, %s, %s, %s, %s, %s, NULL" in normalized:
                visit_type, priority, is_senior, notes = rest
                appointment_id = None
            else:
                appointment_id, visit_type, priority, is_senior, notes = rest

            self.store._seq["token"] += 1
            tid = self.store._seq["token"]
            self.store.queue_tokens[tid] = {
                "id": tid,
                "queue_date": q_date,
                "dept_code": dept_code,
                "token_number": token_number,
                "token_code": token_code,
                "doctor_id": doctor_id,
                "patient_id": patient_id,
                "appointment_id": appointment_id,
                "visit_type": visit_type,
                "priority": priority,
                "is_senior": is_senior,
                "status": "WAITING",
                "notes": notes,
                "called_at": None,
                "completed_at": None,
                "created_at": datetime.now() + timedelta(microseconds=tid),
            }
            self.lastrowid = tid
            return

        if "FROM queue_tokens t INNER JOIN doctors d" in normalized:
            if "WHERE t.id = %s" in normalized:
                tok = self.store.queue_tokens.get(params[0])
                self._rows = [self._hydrate_token(tok)] if tok else []
                return
            # Board query
            q_date = params[0]
            rows = []
            for t in self.store.queue_tokens.values():
                if t["queue_date"] != q_date:
                    continue
                doc = self.store.doctors[t["doctor_id"]]
                if "t.doctor_id = %s" in normalized and t["doctor_id"] != params[1]:
                    continue
                if "LOWER(d.department) = LOWER(%s)" in normalized:
                    dept_param = params[-1].lower()
                    if doc["department"].lower() != dept_param:
                        continue
                rows.append(self._hydrate_token(t))
            rows.sort(key=lambda r: (r["priority"], r["created_at"], r["id"]))
            self._rows = rows
            return

        if normalized.startswith("SELECT id FROM queue_tokens WHERE doctor_id = %s AND queue_date = %s AND status = 'CALLING'"):
            doc_id, q_date = params
            found = [
                {"id": t["id"]}
                for t in self.store.queue_tokens.values()
                if t["doctor_id"] == doc_id and t["queue_date"] == q_date and t["status"] == "CALLING"
            ]
            self._rows = found[:1]
            return

        if normalized.startswith("SELECT id FROM queue_tokens WHERE doctor_id = %s AND queue_date = %s AND status = 'WAITING'"):
            doc_id, q_date = params
            waiting = [
                t
                for t in self.store.queue_tokens.values()
                if t["doctor_id"] == doc_id and t["queue_date"] == q_date and t["status"] == "WAITING"
            ]
            waiting.sort(key=lambda r: (r["priority"], r["created_at"], r["id"]))
            self._rows = [{"id": waiting[0]["id"]}] if waiting else []
            return

        if normalized.startswith("UPDATE queue_tokens SET status = 'COMPLETED', completed_at = NOW() WHERE id = %s"):
            tid = params[0]
            self.store.queue_tokens[tid]["status"] = "COMPLETED"
            self.store.queue_tokens[tid]["completed_at"] = datetime.now()
            return

        if normalized.startswith("UPDATE queue_tokens SET status = 'CALLING', called_at = NOW() WHERE id = %s"):
            tid = params[0]
            self.store.queue_tokens[tid]["status"] = "CALLING"
            self.store.queue_tokens[tid]["called_at"] = datetime.now()
            return

        if normalized.startswith("SELECT COUNT(*) AS remaining FROM queue_tokens"):
            doc_id, q_date = params
            rem = sum(
                1
                for t in self.store.queue_tokens.values()
                if t["doctor_id"] == doc_id and t["queue_date"] == q_date and t["status"] == "WAITING"
            )
            self._rows = [{"remaining": rem}]
            return

        if normalized.startswith("SELECT id, doctor_id, queue_date, status, notes FROM queue_tokens WHERE id = %s"):
            tok = self.store.queue_tokens.get(params[0])
            self._rows = [
                {
                    "id": tok["id"],
                    "doctor_id": tok["doctor_id"],
                    "queue_date": tok["queue_date"],
                    "status": tok["status"],
                    "notes": tok["notes"],
                }
            ] if tok else []
            return

        if normalized.startswith("SELECT token_code FROM queue_tokens WHERE doctor_id = %s"):
            doc_id, q_date, exclude_id = params
            found = [
                {"token_code": t["token_code"]}
                for t in self.store.queue_tokens.values()
                if t["doctor_id"] == doc_id
                and t["queue_date"] == q_date
                and t["status"] == "CALLING"
                and t["id"] != exclude_id
            ]
            self._rows = found[:1]
            return

        if normalized.startswith("UPDATE queue_tokens SET status = '"):
            notes, tid = params
            tok = self.store.queue_tokens[tid]
            tok["notes"] = notes
            if "SET status = 'CALLING'" in normalized:
                tok["status"] = "CALLING"
                tok["called_at"] = datetime.now()
                tok["completed_at"] = None
            elif "SET status = 'COMPLETED'" in normalized:
                tok["status"] = "COMPLETED"
                tok["completed_at"] = datetime.now()
            elif "SET status = 'WAITING'" in normalized:
                tok["status"] = "WAITING"
                tok["called_at"] = None
                tok["completed_at"] = None
            elif "SET status = 'SKIPPED'" in normalized:
                tok["status"] = "SKIPPED"
                tok["completed_at"] = None
            return

        raise NotImplementedError(f"Unhandled SQL in FakeMySQLCursor: {normalized}")

    def fetchone(self) -> Any:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def _hydrate_appointment(self, a: dict[str, Any]) -> dict[str, Any]:
        doc = self.store.doctors[a["doctor_id"]]
        pat = self.store.patients[a["patient_id"]]
        return {
            **a,
            "doctor_name": doc["name"],
            "department": doc["department"],
            "dept_code": doc["dept_code"],
            "room_number": doc["room_number"],
            "is_available": doc["is_available"],
            "patient_name": pat["full_name"],
            "patient_phone": pat["phone"],
            "patient_age": pat["age"],
            "patient_gender": pat["gender"],
        }

    def _hydrate_token(self, t: dict[str, Any]) -> dict[str, Any]:
        doc = self.store.doctors[t["doctor_id"]]
        pat = self.store.patients[t["patient_id"]]
        return {
            **t,
            "doctor_name": doc["name"],
            "department": doc["department"],
            "room_number": doc["room_number"],
            "avg_consult_mins": doc["avg_consult_mins"],
            "patient_name": pat["full_name"],
            "patient_phone": pat["phone"],
            "patient_age": pat["age"],
        }


@pytest.fixture()
def store(monkeypatch: pytest.MonkeyPatch) -> InMemoryOPDStore:
    mem_store = InMemoryOPDStore()

    @contextmanager
    def fake_db_cursor(*, dictionary: bool = True, transactional: bool = False) -> Iterator[FakeMySQLCursor]:
        cursor = FakeMySQLCursor(mem_store)
        try:
            yield cursor
            if transactional:
                mem_store.commits += 1
        except Exception:
            if transactional:
                mem_store.rollbacks += 1
            raise

    monkeypatch.setattr(queue_service, "db_cursor", fake_db_cursor)
    return mem_store


@pytest.fixture()
def client(store: InMemoryOPDStore) -> TestClient:
    return TestClient(app)


# ---------------------------------------------------------------------------
# Unit & API Functional Tests
# ---------------------------------------------------------------------------
def test_compute_priority_rules() -> None:
    assert queue_service.compute_priority(VisitType.EMERGENCY, 25) == (1, False)
    assert queue_service.compute_priority(VisitType.EMERGENCY, 70) == (1, True)
    assert queue_service.compute_priority(VisitType.APPOINTMENT, 30) == (2, False)
    assert queue_service.compute_priority(VisitType.WALK_IN, 60) == (2, True)
    assert queue_service.compute_priority(VisitType.WALK_IN, 59) == (3, False)


def test_token_creation_and_priority_ordering_and_call_next(client: TestClient) -> None:
    # 1. Register a regular walk-in (Priority 3)
    res_walkin = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Regular Walkin",
            "phone": "01711111111",
            "age": 32,
            "gender": "MALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res_walkin.status_code == 201
    t_walkin = res_walkin.json()
    assert t_walkin["token_code"] == "CAT-001"
    assert t_walkin["priority"] == 3

    # 2. Register a senior walk-in (age >= 60 -> Priority 2)
    res_senior = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Senior Citizen",
            "phone": "01722222222",
            "age": 65,
            "gender": "FEMALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res_senior.status_code == 201
    t_senior = res_senior.json()
    assert t_senior["token_code"] == "CAT-002"
    assert t_senior["priority"] == 2
    assert t_senior["is_senior"] is True

    # 3. Register an ocular emergency patient last (Priority 1 -> jumps to front!)
    res_emerg = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Emergency Eye Trauma",
            "phone": "01733333333",
            "age": 28,
            "gender": "MALE",
            "visit_type": "EMERGENCY",
        },
    )
    assert res_emerg.status_code == 201
    t_emerg = res_emerg.json()
    assert t_emerg["token_code"] == "CAT-003"
    assert t_emerg["priority"] == 1

    # Verify live board order & wait-time estimation (avg_consult_mins = 12)
    board_res = client.get("/api/queue/board", params={"doctor_id": 1})
    assert board_res.status_code == 200
    waiting = board_res.json()["waiting"]
    assert [w["token_code"] for w in waiting] == ["CAT-003", "CAT-002", "CAT-001"]
    assert [w["patients_ahead"] for w in waiting] == [0, 1, 2]
    assert [w["estimated_wait_mins"] for w in waiting] == [0, 12, 24]

    # Call next #1 -> should call CAT-003 (Emergency)
    call1 = client.post("/api/queue/doctors/1/call-next")
    assert call1.status_code == 200
    assert call1.json()["called_token"]["token_code"] == "CAT-003"
    assert call1.json()["completed_token"] is None
    assert call1.json()["remaining_waiting"] == 2

    # Call next #2 -> completes CAT-003, calls CAT-002 (Senior)
    call2 = client.post("/api/queue/doctors/1/call-next")
    assert call2.status_code == 200
    assert call2.json()["completed_token"]["token_code"] == "CAT-003"
    assert call2.json()["completed_token"]["status"] == "COMPLETED"
    assert call2.json()["called_token"]["token_code"] == "CAT-002"
    assert call2.json()["called_token"]["status"] == "CALLING"
    assert call2.json()["remaining_waiting"] == 1


def test_appointment_booking_duplicate_prevention_and_checkin(client: TestClient) -> None:
    today_str = date.today().isoformat()
    payload = {
        "doctor_id": 1,
        "appointment_date": today_str,
        "slot_time": "10:30:00",
        "full_name": "Nadia Sultana",
        "phone": "01744444444",
        "age": 45,
        "gender": "FEMALE",
        "reason": "Eye checkup",
    }
    res = client.post("/api/appointments", json=payload)
    assert res.status_code == 201
    appt = res.json()
    assert appt["status"] == "BOOKED"

    # Duplicate booking for same doctor/date/time/patient -> 409 Conflict
    dup_res = client.post("/api/appointments", json=payload)
    assert dup_res.status_code == 409

    # Check in appointment -> issues APPOINTMENT priority-2 token
    checkin_res = client.post(f"/api/appointments/{appt['id']}/checkin")
    assert checkin_res.status_code == 201
    token = checkin_res.json()
    assert token["visit_type"] == "APPOINTMENT"
    assert token["priority"] == 2
    assert token["token_code"] == "CAT-001"

    # Second check-in on same appointment -> 409 Conflict
    dup_checkin = client.post(f"/api/appointments/{appt['id']}/checkin")
    assert dup_checkin.status_code == 409

    # Lookup token by code & phone
    lookup = client.get("/api/queue/lookup", params={"token_code": "CAT-001"})
    assert lookup.status_code == 200
    assert lookup.json()[0]["patient_name"] == "Nadia Sultana"


def test_cancel_appointment_frees_slot_and_empty_call_next(client: TestClient) -> None:
    today_str = date.today().isoformat()
    payload = {
        "doctor_id": 1,
        "appointment_date": today_str,
        "slot_time": "11:00:00",
        "full_name": "Cancel Test",
        "phone": "01788880001",
        "age": 34,
        "gender": "MALE",
    }
    appt = client.post("/api/appointments", json=payload).json()
    cancel_res = client.patch(f"/api/appointments/{appt['id']}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "CANCELLED"

    # Re-booking the cancelled slot now succeeds
    rebook_res = client.post("/api/appointments", json=payload)
    assert rebook_res.status_code == 201

    # Empty queue call-next returns 200 with called_token=None; unknown doctor -> 404
    empty_call = client.post("/api/queue/doctors/1/call-next")
    assert empty_call.status_code == 200
    assert empty_call.json()["called_token"] is None
    assert client.post("/api/queue/doctors/999/call-next").status_code == 404


def test_token_status_transitions_and_error_codes(client: TestClient, store: InMemoryOPDStore) -> None:
    created = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Status Test",
            "phone": "01755555555",
            "age": 29,
            "gender": "OTHER",
            "visit_type": "WALK_IN",
        },
    ).json()
    tid = created["id"]

    # Invalid same-status transition WAITING -> WAITING => 400
    r_same = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "WAITING"})
    assert r_same.status_code == 400

    # Valid WAITING -> SKIPPED (e.g., pupil dilation hold) => 200
    r_skip = client.patch(
        f"/api/queue/tokens/{tid}/status",
        json={"status": "SKIPPED", "notes": "Pupil dilation drops instilled — recall in 20m"},
    )
    assert r_skip.status_code == 200
    assert r_skip.json()["status"] == "SKIPPED"
    assert "dilation" in r_skip.json()["notes"].lower()

    # Valid SKIPPED -> WAITING (re-queue) => 200
    r_requeue = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "WAITING"})
    assert r_requeue.status_code == 200
    assert r_requeue.json()["status"] == "WAITING"

    # Call next -> CALLING, then COMPLETED
    client.post("/api/queue/doctors/1/call-next")
    r_complete = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "COMPLETED"})
    assert r_complete.status_code == 200
    assert r_complete.json()["status"] == "COMPLETED"

    # Invalid terminal transition COMPLETED -> WAITING => 400
    r_terminal = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "WAITING"})
    assert r_terminal.status_code == 400

    # Non-existent token => 404
    r_missing = client.patch("/api/queue/tokens/99999/status", json={"status": "SKIPPED"})
    assert r_missing.status_code == 404

    # Invalid enum value => 422
    r_invalid = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "UNKNOWN_STATE"})
    assert r_invalid.status_code == 422

    # Rollback count incremented on domain exceptions inside transactions
    assert store.rollbacks >= 2


def test_capacity_limit_and_emergency_override(client: TestClient) -> None:
    # Doctor 2 has daily_capacity=2 in fixture
    for idx in range(2):
        res = client.post(
            "/api/queue/tokens",
            json={
                "doctor_id": 2,
                "full_name": f"Walkin {idx}",
                "phone": f"0176666000{idx}",
                "age": 30,
                "gender": "MALE",
                "visit_type": "WALK_IN",
            },
        )
        assert res.status_code == 201

    # 3rd walk-in blocked due to capacity => 400
    res_full = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 2,
            "full_name": "Walkin Over Capacity",
            "phone": "01766660009",
            "age": 30,
            "gender": "MALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res_full.status_code == 400

    # Emergency bypasses daily_capacity => 201
    res_emerg = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 2,
            "full_name": "Urgent Trauma",
            "phone": "01766669999",
            "age": 40,
            "gender": "FEMALE",
            "visit_type": "EMERGENCY",
        },
    )
    assert res_emerg.status_code == 201
    assert res_emerg.json()["token_code"] == "RET-003"


def test_doctors_live_counts_and_availability_toggle(client: TestClient) -> None:
    client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Patient A",
            "phone": "01777770001",
            "age": 25,
            "gender": "MALE",
            "visit_type": "WALK_IN",
        },
    )
    docs = client.get("/api/doctors").json()
    doc1 = next(d for d in docs if d["id"] == 1)
    assert doc1["waiting_count"] == 1
    assert doc1["calling_count"] == 0

    # Unavailable doctor rejects walk-in
    res_unavail = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 3,
            "full_name": "Patient B",
            "phone": "01777770002",
            "age": 50,
            "gender": "FEMALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res_unavail.status_code == 400

    # Toggle doctor 3 available -> now accepts walk-ins
    patch_doc = client.patch("/api/doctors/3/availability", json={"is_available": True})
    assert patch_doc.status_code == 200
    assert patch_doc.json()["is_available"] is True


# ---------------------------------------------------------------------------
# Optional Live MySQL 8.x Integration Tests (enabled via RUN_MYSQL_TESTS=1)
# ---------------------------------------------------------------------------
@pytest.mark.mysql
@pytest.mark.skipif(
    os.getenv("RUN_MYSQL_TESTS") != "1",
    reason="Set RUN_MYSQL_TESTS=1 with a running MySQL 8.x test database to run live DB tests.",
)
def test_mysql_live_call_next_transaction() -> None:
    """Verify end-to-end SQL execution against real MySQL 8.x test database."""
    live_client = TestClient(app)
    health = live_client.get("/api/health").json()
    assert health["database"] == "connected"

    res = live_client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "MySQL Integration Patient",
            "phone": "01999998888",
            "age": 68,
            "gender": "MALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res.status_code == 201
    token_id = res.json()["id"]

    call_res = live_client.post("/api/queue/doctors/1/call-next")
    assert call_res.status_code == 200

    # Clean up or complete token
    board = live_client.get("/api/queue/board", params={"doctor_id": 1}).json()
    assert isinstance(board["calling"], list)
    assert token_id > 0
