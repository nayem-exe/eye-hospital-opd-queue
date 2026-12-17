"""Automated pytest suite covering two-stage Eye OPD flow (Optometry -> Doctor),
priority ordering, duplicate booking prevention, invalid status transitions,
call-next transactions, and wait-time estimation.

Running unit & API tests (no MySQL required):
    cd backend && uv run pytest -v

Running against a real MySQL 8.x test database (`hospital_opd_test`):
    RUN_MYSQL_TESTS=1 DB_NAME=hospital_opd_test uv run pytest -v -m mysql
"""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
import os
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.schemas import VisitType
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
                "role": "OPHTHALMOLOGIST",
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
                "role": "OPHTHALMOLOGIST",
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
                "role": "OPHTHALMOLOGIST",
                "department": "Glaucoma Clinic",
                "dept_code": "GLC",
                "room_number": "EYE-202",
                "avg_consult_mins": 15,
                "daily_capacity": 25,
                "is_available": False,
            },
            6: {
                "id": 6,
                "name": "Optom. Mahbub Alam",
                "role": "OPTOMETRIST",
                "department": "Optometry & Refraction",
                "dept_code": "OPT",
                "room_number": "EYE-102",
                "avg_consult_mins": 8,
                "daily_capacity": 60,
                "is_available": True,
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
        if "FROM doctors d LEFT JOIN queue_tokens qt" in normalized and "WHERE d.role = 'OPTOMETRIST'" not in normalized:
            q_date = params[0]
            dept_filter = params[1].lower() if len(params) > 1 else None
            results = []
            for doc in sorted(
                self.store.doctors.values(),
                key=lambda x: (x["role"], x["department"], x["id"]),
            ):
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

        # 1b. Least-busy Optometrist selection
        if "FROM doctors d LEFT JOIN queue_tokens qt" in normalized and "WHERE d.role = 'OPTOMETRIST'" in normalized:
            q_date = params[0]
            optoms = []
            for doc in self.store.doctors.values():
                if doc["role"] == "OPTOMETRIST" and doc["is_available"]:
                    active_load = sum(
                        1
                        for t in self.store.queue_tokens.values()
                        if t["doctor_id"] == doc["id"]
                        and t["queue_date"] == q_date
                        and t["status"] in ("WAITING", "CALLING")
                    )
                    optoms.append({**doc, "active_load": active_load})
            optoms.sort(key=lambda x: (x["active_load"], x["id"]))
            self._rows = optoms[:1]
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
            doc_id, target_id, q_date = params
            count = sum(
                1
                for t in self.store.queue_tokens.values()
                if (t["doctor_id"] == doc_id or t["target_doctor_id"] == target_id)
                and t["queue_date"] == q_date
                and t["status"] != "SKIPPED"
            )
            self._rows = [{"issued_today": count}]
            return

        if normalized.startswith("SELECT token_code FROM queue_tokens WHERE patient_id = %s"):
            pid, doc_id, target_id, q_date = params
            found = [
                {"token_code": t["token_code"]}
                for t in self.store.queue_tokens.values()
                if t["patient_id"] == pid
                and (t["doctor_id"] == doc_id or t["target_doctor_id"] == target_id)
                and t["queue_date"] == q_date
                and t["status"] in ("WAITING", "CALLING")
            ]
            self._rows = found[:1]
            return

        if normalized.startswith("SELECT id FROM queue_tokens WHERE parent_token_id = %s"):
            parent_id = params[0]
            found = [
                {"id": t["id"]}
                for t in self.store.queue_tokens.values()
                if t["parent_token_id"] == parent_id
            ]
            self._rows = found[:1]
            return

        if normalized.startswith("INSERT INTO queue_tokens"):
            if "VALUES (%s, %s, %s, %s, 'DOCTOR'" in normalized:
                (
                    q_date,
                    dept_code,
                    token_number,
                    token_code,
                    doctor_id,
                    target_doctor_id,
                    parent_token_id,
                    patient_id,
                    appointment_id,
                    visit_type,
                    priority,
                    is_senior,
                    notes,
                ) = params
                queue_stage = "DOCTOR"
            elif "NULL, %s, NULL, %s, %s, %s, 'WAITING'" in normalized:
                (
                    q_date,
                    dept_code,
                    token_number,
                    token_code,
                    queue_stage,
                    doctor_id,
                    target_doctor_id,
                    patient_id,
                    visit_type,
                    priority,
                    is_senior,
                    notes,
                ) = params
                parent_token_id = None
                appointment_id = None
            else:
                (
                    q_date,
                    dept_code,
                    token_number,
                    token_code,
                    queue_stage,
                    doctor_id,
                    target_doctor_id,
                    patient_id,
                    appointment_id,
                    visit_type,
                    priority,
                    is_senior,
                    notes,
                ) = params
                parent_token_id = None

            self.store._seq["token"] += 1
            tid = self.store._seq["token"]
            self.store.queue_tokens[tid] = {
                "id": tid,
                "queue_date": q_date,
                "dept_code": dept_code,
                "token_number": token_number,
                "token_code": token_code,
                "queue_stage": queue_stage,
                "doctor_id": doctor_id,
                "target_doctor_id": target_doctor_id,
                "parent_token_id": parent_token_id,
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

            # Lookup query by token_code or phone
            if "UPPER(t.token_code) = UPPER(%s)" in normalized or "p.phone LIKE %s" in normalized:
                q_date, val = params
                rows = []
                for t in self.store.queue_tokens.values():
                    if t["queue_date"] != q_date:
                        continue
                    pat = self.store.patients[t["patient_id"]]
                    if "UPPER(t.token_code)" in normalized and t["token_code"].upper() != val.upper():
                        continue
                    if "p.phone LIKE" in normalized and val.strip("%") not in pat["phone"]:
                        continue
                    rows.append(self._hydrate_token(t))
                rows.sort(key=lambda r: (r["created_at"], r["id"]))
                self._rows = rows
                return

            # Board query
            q_date = params[0]
            idx = 1
            doc_filter = None
            dept_filter = None
            stage_filter = None
            if "t.doctor_id = %s" in normalized:
                doc_filter = params[idx]
                idx += 1
            if "LOWER(d.department) = LOWER(%s)" in normalized:
                dept_filter = params[idx].lower()
                idx += 1
            if "t.queue_stage = %s" in normalized:
                stage_filter = params[idx]
                idx += 1

            rows = []
            for t in self.store.queue_tokens.values():
                if t["queue_date"] != q_date:
                    continue
                doc = self.store.doctors[t["doctor_id"]]
                if doc_filter is not None and t["doctor_id"] != doc_filter:
                    continue
                if dept_filter is not None and doc["department"].lower() != dept_filter:
                    continue
                if stage_filter is not None and t["queue_stage"] != stage_filter:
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

        if normalized.startswith("SELECT id, doctor_id, queue_date, queue_stage, target_doctor_id, status, notes FROM queue_tokens WHERE id = %s"):
            tok = self.store.queue_tokens.get(params[0])
            self._rows = [
                {
                    "id": tok["id"],
                    "doctor_id": tok["doctor_id"],
                    "queue_date": tok["queue_date"],
                    "queue_stage": tok["queue_stage"],
                    "target_doctor_id": tok["target_doctor_id"],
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
            "doctor_role": doc["role"],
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
        tdoc = self.store.doctors.get(t["target_doctor_id"]) if t.get("target_doctor_id") else None
        pat = self.store.patients[t["patient_id"]]
        return {
            **t,
            "doctor_name": doc["name"],
            "doctor_role": doc["role"],
            "department": doc["department"],
            "room_number": doc["room_number"],
            "avg_consult_mins": doc["avg_consult_mins"],
            "target_doctor_name": tdoc["name"] if tdoc else None,
            "target_department": tdoc["department"] if tdoc else None,
            "target_room_number": tdoc["room_number"] if tdoc else None,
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


def test_two_stage_optometry_to_doctor_flow(client: TestClient) -> None:
    # 1. Walk-in for Dr. Ayesha (id=1, Cataract) enters Stage 1 Optometry first
    res_walkin = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Regular Eye Patient",
            "phone": "01711111111",
            "age": 32,
            "gender": "MALE",
            "visit_type": "WALK_IN",
            "notes": "[OU] Blurry distance vision",
        },
    )
    assert res_walkin.status_code == 201
    t1 = res_walkin.json()
    assert t1["queue_stage"] == "OPTOMETRY"
    assert t1["token_code"] == "OPT-001"
    assert t1["doctor_id"] == 6  # Optom. Mahbub Alam
    assert t1["target_doctor_id"] == 1
    assert t1["target_doctor_name"] == "Dr. Ayesha Rahman"
    assert t1["priority"] == 3

    # 2. Senior citizen walk-in for Cataract enters Stage 1 Optometry with Priority 2
    res_senior = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Senior Cataract Patient",
            "phone": "01722222222",
            "age": 66,
            "gender": "FEMALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res_senior.status_code == 201
    t2 = res_senior.json()
    assert t2["queue_stage"] == "OPTOMETRY"
    assert t2["token_code"] == "OPT-002"
    assert t2["priority"] == 2

    # Verify Optometry board order (OPT-002 senior ahead of OPT-001 regular)
    opt_board = client.get("/api/queue/board", params={"queue_stage": "OPTOMETRY"}).json()
    assert [w["token_code"] for w in opt_board["waiting"]] == ["OPT-002", "OPT-001"]
    assert [w["estimated_wait_mins"] for w in opt_board["waiting"]] == [0, 8]

    # 3. Optometrist calls next (OPT-002), then marks COMPLETED with workup notes -> auto-forwards to Dr. Ayesha!
    call_opt = client.post("/api/queue/doctors/6/call-next")
    assert call_opt.status_code == 200
    assert call_opt.json()["called_token"]["token_code"] == "OPT-002"

    complete_opt = client.patch(
        f"/api/queue/tokens/{t2['id']}/status",
        json={"status": "COMPLETED", "notes": "VA OD 6/18, OS 6/24, IOP 15"},
    )
    assert complete_opt.status_code == 200
    completed_data = complete_opt.json()
    assert completed_data["status"] == "COMPLETED"
    assert completed_data["forwarded_token"] is not None
    doc_tok = completed_data["forwarded_token"]
    assert doc_tok["queue_stage"] == "DOCTOR"
    assert doc_tok["token_code"] == "CAT-001"
    assert doc_tok["doctor_id"] == 1
    assert doc_tok["priority"] == 2
    assert "VA OD 6/18" in doc_tok["notes"]

    # 4. Lookup by phone shows BOTH Stage 1 (COMPLETED) and Stage 2 (WAITING)
    lookup = client.get("/api/queue/lookup", params={"phone": "01722222222"}).json()
    assert [(item["token_code"], item["queue_stage"], item["status"]) for item in lookup] == [
        ("OPT-002", "OPTOMETRY", "COMPLETED"),
        ("CAT-001", "DOCTOR", "WAITING"),
    ]

    # 5. Doctor calls next in Cataract -> calls CAT-001
    call_doc = client.post("/api/queue/doctors/1/call-next")
    assert call_doc.status_code == 200
    assert call_doc.json()["called_token"]["token_code"] == "CAT-001"


def test_emergency_fast_track_and_optometry_only_visit(client: TestClient) -> None:
    # Ocular emergency fast-tracks directly to Stage 2 Doctor (skips Optometry)
    res_emerg = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 1,
            "full_name": "Ocular Trauma",
            "phone": "01733333333",
            "age": 28,
            "gender": "MALE",
            "visit_type": "EMERGENCY",
        },
    )
    assert res_emerg.status_code == 201
    emerg = res_emerg.json()
    assert emerg["queue_stage"] == "DOCTOR"
    assert emerg["token_code"] == "CAT-001"
    assert emerg["priority"] == 1

    # Optometry-only visit (doctor_id=6) does NOT forward to any Doctor upon completion
    res_opt = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 6,
            "full_name": "Glasses Check",
            "phone": "01733334444",
            "age": 24,
            "gender": "FEMALE",
            "visit_type": "WALK_IN",
        },
    )
    assert res_opt.status_code == 201
    opt_only = res_opt.json()
    assert opt_only["target_doctor_id"] is None
    client.post("/api/queue/doctors/6/call-next")
    done_res = client.patch(f"/api/queue/tokens/{opt_only['id']}/status", json={"status": "COMPLETED"})
    assert done_res.status_code == 200
    assert done_res.json()["forwarded_token"] is None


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
        "reason": "[OU] Eye checkup",
    }
    res = client.post("/api/appointments", json=payload)
    assert res.status_code == 201
    appt = res.json()
    assert appt["status"] == "BOOKED"

    # Duplicate booking for same doctor/date/time/patient -> 409 Conflict
    dup_res = client.post("/api/appointments", json=payload)
    assert dup_res.status_code == 409

    # Check in appointment -> enters Stage 1 Optometry targeting Dr. Ayesha (id=1)
    checkin_res = client.post(f"/api/appointments/{appt['id']}/checkin")
    assert checkin_res.status_code == 201
    token = checkin_res.json()
    assert token["visit_type"] == "APPOINTMENT"
    assert token["priority"] == 2
    assert token["queue_stage"] == "OPTOMETRY"
    assert token["token_code"] == "OPT-001"
    assert token["target_doctor_id"] == 1

    # Second check-in on same appointment -> 409 Conflict
    dup_checkin = client.post(f"/api/appointments/{appt['id']}/checkin")
    assert dup_checkin.status_code == 409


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
            "doctor_id": 6,
            "full_name": "Status Test",
            "phone": "01755555555",
            "age": 29,
            "gender": "OTHER",
            "visit_type": "WALK_IN",
        },
    ).json()
    tid = created["id"]

    # Invalid same-status transition WAITING -> WAITING => 400
    assert client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "WAITING"}).status_code == 400

    # Valid WAITING -> SKIPPED (e.g. pupil dilation hold) => 200
    r_skip = client.patch(
        f"/api/queue/tokens/{tid}/status",
        json={"status": "SKIPPED", "notes": "Pupil dilation drops instilled — recall in 20m"},
    )
    assert r_skip.status_code == 200
    assert r_skip.json()["status"] == "SKIPPED"

    # Valid SKIPPED -> WAITING (re-queue) => 200
    r_requeue = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "WAITING"})
    assert r_requeue.status_code == 200
    assert r_requeue.json()["status"] == "WAITING"

    # Call next -> CALLING, then COMPLETED
    client.post("/api/queue/doctors/6/call-next")
    r_complete = client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "COMPLETED"})
    assert r_complete.status_code == 200
    assert r_complete.json()["status"] == "COMPLETED"

    # Invalid terminal transition COMPLETED -> WAITING => 400
    assert client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "WAITING"}).status_code == 400

    # Non-existent token => 404
    assert client.patch("/api/queue/tokens/99999/status", json={"status": "SKIPPED"}).status_code == 404

    # Invalid enum value => 422
    assert client.patch(f"/api/queue/tokens/{tid}/status", json={"status": "UNKNOWN_STATE"}).status_code == 422

    # Rollback count incremented on domain exceptions inside transactions
    assert store.rollbacks >= 2


def test_capacity_limit_and_emergency_override(client: TestClient) -> None:
    # Doctor 2 (Retina) has daily_capacity=2 in fixture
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

    # Emergency bypasses daily_capacity and enters Doctor stage directly => 201
    res_emerg = client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 2,
            "full_name": "Urgent Retinal Tear",
            "phone": "01766669999",
            "age": 40,
            "gender": "FEMALE",
            "visit_type": "EMERGENCY",
        },
    )
    assert res_emerg.status_code == 201
    assert res_emerg.json()["token_code"] == "RET-001"
    assert res_emerg.json()["queue_stage"] == "DOCTOR"


def test_doctors_live_counts_and_availability_toggle(client: TestClient) -> None:
    client.post(
        "/api/queue/tokens",
        json={
            "doctor_id": 6,
            "full_name": "Patient A",
            "phone": "01777770001",
            "age": 25,
            "gender": "MALE",
            "visit_type": "WALK_IN",
        },
    )
    docs = client.get("/api/doctors").json()
    optom = next(d for d in docs if d["id"] == 6)
    assert optom["waiting_count"] == 1
    assert optom["calling_count"] == 0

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

    # Toggle doctor 3 available -> now accepts patients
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
    """Verify end-to-end two-stage SQL execution against real MySQL 8.x test database."""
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
    assert res.json()["queue_stage"] == "OPTOMETRY"

    call_res = live_client.post(f"/api/queue/doctors/{res.json()['doctor_id']}/call-next")
    assert call_res.status_code == 200
    assert token_id > 0
