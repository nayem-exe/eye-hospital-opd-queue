"""Core Eye OPD queue, appointment, and two-stage Optometry -> Doctor workflow services."""

from datetime import date, datetime, time, timedelta
import secrets
from typing import Any, Optional

from mysql.connector import Error as MySQLError, errorcode

from app.db import db_cursor
from app.exceptions import (
    BusinessRuleViolationError,
    DuplicateConflictError,
    InvalidStateTransitionError,
    ResourceNotFoundError,
)
from app.schemas import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentStatus,
    BoardSummary,
    CallNextResponse,
    DoctorOut,
    DoctorRole,
    Gender,
    QueueBoardResponse,
    QueueStage,
    QueueTokenCreate,
    QueueTokenOut,
    TokenStatus,
    VisitType,
)

# Explicit finite state machine for queue tokens
ALLOWED_TOKEN_TRANSITIONS: dict[TokenStatus, set[TokenStatus]] = {
    TokenStatus.WAITING: {TokenStatus.CALLING, TokenStatus.SKIPPED, TokenStatus.COMPLETED},
    TokenStatus.CALLING: {TokenStatus.COMPLETED, TokenStatus.SKIPPED, TokenStatus.WAITING},
    TokenStatus.SKIPPED: {TokenStatus.WAITING, TokenStatus.CALLING, TokenStatus.COMPLETED},
    TokenStatus.COMPLETED: set(),  # Terminal state
}


def compute_priority(visit_type: VisitType, age: int) -> tuple[int, bool]:
    """Compute deterministic queue priority and senior citizen flag.

    Priority rules:
      1 -> EMERGENCY
      2 -> APPOINTMENT or senior citizen (age >= 60)
      3 -> WALK_IN (under 60)
    """
    is_senior = age >= 60
    if visit_type == VisitType.EMERGENCY:
        return 1, is_senior
    if visit_type == VisitType.APPOINTMENT or is_senior:
        return 2, is_senior
    return 3, False


def _format_slot_time(raw_time: Any) -> str:
    """Convert MySQL TIME (returned as timedelta by mysql-connector) to HH:MM:SS."""
    if isinstance(raw_time, timedelta):
        total_seconds = int(raw_time.total_seconds())
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    if isinstance(raw_time, time):
        return raw_time.strftime("%H:%M:%S")
    return str(raw_time)


def _generate_booking_code(today: date) -> str:
    """Generate a human-friendly unique Eye OPD appointment booking code."""
    suffix = secrets.token_hex(3).upper()
    return f"EYE-{today.strftime('%Y%m%d')}-{suffix}"


def _row_to_token_out(
    row: dict[str, Any],
    *,
    patients_ahead: Optional[int] = None,
    estimated_wait_mins: Optional[int] = None,
    forwarded_token: Optional[QueueTokenOut] = None,
) -> QueueTokenOut:
    return QueueTokenOut(
        id=row["id"],
        queue_date=row["queue_date"],
        dept_code=row["dept_code"],
        token_number=row["token_number"],
        token_code=row["token_code"],
        queue_stage=QueueStage(row.get("queue_stage", QueueStage.DOCTOR.value)),
        doctor_id=row["doctor_id"],
        doctor_name=row["doctor_name"],
        doctor_role=DoctorRole(row.get("doctor_role", DoctorRole.OPHTHALMOLOGIST.value)),
        department=row["department"],
        room_number=row["room_number"],
        avg_consult_mins=row["avg_consult_mins"],
        target_doctor_id=row.get("target_doctor_id"),
        target_doctor_name=row.get("target_doctor_name"),
        target_department=row.get("target_department"),
        target_room_number=row.get("target_room_number"),
        parent_token_id=row.get("parent_token_id"),
        patient_id=row["patient_id"],
        patient_name=row["patient_name"],
        patient_phone=row["patient_phone"],
        patient_age=row["patient_age"],
        appointment_id=row["appointment_id"],
        visit_type=VisitType(row["visit_type"]),
        priority=row["priority"],
        is_senior=bool(row["is_senior"]),
        status=TokenStatus(row["status"]),
        notes=row["notes"],
        called_at=row["called_at"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
        patients_ahead=patients_ahead,
        estimated_wait_mins=estimated_wait_mins,
        forwarded_token=forwarded_token,
    )


def _row_to_appointment_out(row: dict[str, Any]) -> AppointmentOut:
    return AppointmentOut(
        id=row["id"],
        booking_code=row["booking_code"],
        doctor_id=row["doctor_id"],
        doctor_name=row["doctor_name"],
        department=row["department"],
        dept_code=row["dept_code"],
        room_number=row["room_number"],
        patient_id=row["patient_id"],
        patient_name=row["patient_name"],
        patient_phone=row["patient_phone"],
        patient_age=row["patient_age"],
        patient_gender=Gender(row["patient_gender"]),
        appointment_date=row["appointment_date"],
        slot_time=_format_slot_time(row["slot_time"]),
        reason=row["reason"],
        status=AppointmentStatus(row["status"]),
        created_at=row["created_at"],
    )


def _upsert_patient(
    cursor: Any,
    full_name: str,
    phone: str,
    age: int,
    gender: Gender,
) -> int:
    """Insert a patient or update demographics on phone conflict, returning patient.id."""
    cursor.execute(
        """
        INSERT INTO patients (full_name, phone, age, gender)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            full_name = VALUES(full_name),
            age = VALUES(age),
            gender = VALUES(gender)
        """,
        (full_name, phone, age, gender.value),
    )
    cursor.execute("SELECT id FROM patients WHERE phone = %s", (phone,))
    row = cursor.fetchone()
    return int(row["id"])


def _next_department_token_number(cursor: Any, queue_date: date, dept_code: str) -> tuple[int, str]:
    """Atomically increment and return the daily department token sequence and code."""
    cursor.execute(
        """
        INSERT IGNORE INTO daily_token_counters (queue_date, dept_code, last_seq)
        VALUES (%s, %s, 0)
        """,
        (queue_date, dept_code),
    )
    cursor.execute(
        """
        SELECT last_seq
        FROM daily_token_counters
        WHERE queue_date = %s AND dept_code = %s
        FOR UPDATE
        """,
        (queue_date, dept_code),
    )
    row = cursor.fetchone()
    seq = int(row["last_seq"]) + 1
    cursor.execute(
        """
        UPDATE daily_token_counters
        SET last_seq = %s
        WHERE queue_date = %s AND dept_code = %s
        """,
        (seq, queue_date, dept_code),
    )
    return seq, f"{dept_code}-{seq:03d}"


def _fetch_token_by_id(cursor: Any, token_id: int) -> Optional[dict[str, Any]]:
    cursor.execute(
        """
        SELECT
            t.id, t.queue_date, t.dept_code, t.token_number, t.token_code,
            t.queue_stage, t.doctor_id, d.name AS doctor_name, d.role AS doctor_role,
            d.department, d.room_number, d.avg_consult_mins,
            t.target_doctor_id, td.name AS target_doctor_name,
            td.department AS target_department, td.room_number AS target_room_number,
            t.parent_token_id,
            t.patient_id, p.full_name AS patient_name, p.phone AS patient_phone, p.age AS patient_age,
            t.appointment_id, t.visit_type, t.priority, t.is_senior, t.status, t.notes,
            t.called_at, t.completed_at, t.created_at
        FROM queue_tokens t
        INNER JOIN doctors d ON d.id = t.doctor_id
        LEFT JOIN doctors td ON td.id = t.target_doctor_id
        INNER JOIN patients p ON p.id = t.patient_id
        WHERE t.id = %s
        """,
        (token_id,),
    )
    return cursor.fetchone()


def _pick_least_busy_optometrist(
    cursor: Any,
    queue_date: date,
    optometrist_id: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """Select an available Optometrist for Stage 1 workup, load-balanced by active queue size."""
    if optometrist_id is not None:
        cursor.execute(
            """
            SELECT id, name, role, dept_code, room_number, is_available
            FROM doctors
            WHERE id = %s
            FOR UPDATE
            """,
            (optometrist_id,),
        )
        optom = cursor.fetchone()
        if not optom or optom["role"] != DoctorRole.OPTOMETRIST.value:
            raise ResourceNotFoundError(f"Optometrist with id={optometrist_id} not found")
        if not optom["is_available"]:
            raise BusinessRuleViolationError(f"{optom['name']} is currently unavailable.")
        return optom

    cursor.execute(
        """
        SELECT
            d.id, d.name, d.role, d.dept_code, d.room_number, d.is_available,
            COALESCE(SUM(CASE WHEN qt.status IN ('WAITING', 'CALLING') THEN 1 ELSE 0 END), 0) AS active_load
        FROM doctors d
        LEFT JOIN queue_tokens qt
            ON qt.doctor_id = d.id
            AND qt.queue_date = %s
        WHERE d.role = 'OPTOMETRIST'
          AND d.is_available = TRUE
        GROUP BY d.id, d.name, d.role, d.dept_code, d.room_number, d.is_available
        ORDER BY active_load ASC, d.id ASC
        LIMIT 1
        """,
        (queue_date,),
    )
    return cursor.fetchone()


def _resolve_initial_stage(
    cursor: Any,
    *,
    queue_date: date,
    selected_doctor: dict[str, Any],
    visit_type: VisitType,
    skip_optometry: bool = False,
    optometrist_id: Optional[int] = None,
) -> tuple[QueueStage, dict[str, Any], Optional[int]]:
    """Determine Stage 1 (OPTOMETRY) vs direct Stage 2 (DOCTOR) placement."""
    if selected_doctor["role"] == DoctorRole.OPTOMETRIST.value:
        return QueueStage.OPTOMETRY, selected_doctor, None

    # Ocular emergencies or explicit fast-track go directly to the Ophthalmologist
    if visit_type == VisitType.EMERGENCY or skip_optometry:
        return QueueStage.DOCTOR, selected_doctor, int(selected_doctor["id"])

    optometrist = _pick_least_busy_optometrist(cursor, queue_date, optometrist_id=optometrist_id)
    if optometrist is not None:
        return QueueStage.OPTOMETRY, optometrist, int(selected_doctor["id"])

    # Graceful fallback if all Optometrists are off-duty
    return QueueStage.DOCTOR, selected_doctor, int(selected_doctor["id"])


def _forward_optometry_to_doctor(
    cursor: Any,
    stage1_row: dict[str, Any],
) -> Optional[QueueTokenOut]:
    """Automatically enqueue a completed Stage 1 Optometry patient into Stage 2 Doctor queue."""
    if (
        stage1_row["queue_stage"] != QueueStage.OPTOMETRY.value
        or stage1_row["target_doctor_id"] is None
    ):
        return None

    # Idempotency check: never create duplicate Stage 2 token for the same parent token
    cursor.execute(
        "SELECT id FROM queue_tokens WHERE parent_token_id = %s FOR UPDATE",
        (stage1_row["id"],),
    )
    if cursor.fetchone():
        return None

    target_doc_id = int(stage1_row["target_doctor_id"])
    cursor.execute(
        "SELECT id, name, dept_code FROM doctors WHERE id = %s FOR UPDATE",
        (target_doc_id,),
    )
    target_doc = cursor.fetchone()
    if not target_doc:
        return None

    q_date = stage1_row["queue_date"]
    token_number, token_code = _next_department_token_number(
        cursor, q_date, target_doc["dept_code"]
    )
    prefix = f"[From Optometry {stage1_row['token_code']}]"
    raw_notes = (stage1_row["notes"] or "").strip()
    forwarded_notes = f"{prefix} {raw_notes}".strip()[:255] if raw_notes else prefix

    cursor.execute(
        """
        INSERT INTO queue_tokens (
            queue_date, dept_code, token_number, token_code,
            queue_stage, doctor_id, target_doctor_id, parent_token_id,
            patient_id, appointment_id,
            visit_type, priority, is_senior, status, notes
        )
        VALUES (%s, %s, %s, %s, 'DOCTOR', %s, %s, %s, %s, %s, %s, %s, %s, 'WAITING', %s)
        """,
        (
            q_date,
            target_doc["dept_code"],
            token_number,
            token_code,
            target_doc_id,
            target_doc_id,
            stage1_row["id"],
            stage1_row["patient_id"],
            stage1_row["appointment_id"],
            stage1_row["visit_type"],
            stage1_row["priority"],
            bool(stage1_row["is_senior"]),
            forwarded_notes,
        ),
    )
    child_id = cursor.lastrowid
    child_row = _fetch_token_by_id(cursor, child_id)
    return _row_to_token_out(child_row)


def list_doctors_with_live_counts(department: Optional[str] = None) -> list[DoctorOut]:
    """Return doctors & optometrists with today's live WAITING, CALLING, and COMPLETED counts."""
    today = date.today()
    params: list[Any] = [today]
    where_clause = ""
    if department:
        where_clause = "WHERE LOWER(d.department) = LOWER(%s)"
        params.append(department.strip())

    sql = f"""
        SELECT
            d.id,
            d.name,
            d.role,
            d.department,
            d.dept_code,
            d.room_number,
            d.avg_consult_mins,
            d.daily_capacity,
            d.is_available,
            COALESCE(SUM(CASE WHEN qt.status = 'WAITING' THEN 1 ELSE 0 END), 0) AS waiting_count,
            COALESCE(SUM(CASE WHEN qt.status = 'CALLING' THEN 1 ELSE 0 END), 0) AS calling_count,
            COALESCE(SUM(CASE WHEN qt.status = 'COMPLETED' THEN 1 ELSE 0 END), 0) AS completed_count
        FROM doctors d
        LEFT JOIN queue_tokens qt
            ON qt.doctor_id = d.id
            AND qt.queue_date = %s
        {where_clause}
        GROUP BY
            d.id, d.name, d.role, d.department, d.dept_code,
            d.room_number, d.avg_consult_mins, d.daily_capacity, d.is_available
        ORDER BY d.role DESC, d.department ASC, d.id ASC
    """
    with db_cursor(dictionary=True, transactional=False) as cursor:
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()

    return [
        DoctorOut(
            id=row["id"],
            name=row["name"],
            role=DoctorRole(row.get("role", DoctorRole.OPHTHALMOLOGIST.value)),
            department=row["department"],
            dept_code=row["dept_code"],
            room_number=row["room_number"],
            avg_consult_mins=row["avg_consult_mins"],
            daily_capacity=row["daily_capacity"],
            is_available=bool(row["is_available"]),
            waiting_count=int(row["waiting_count"]),
            calling_count=int(row["calling_count"]),
            completed_count=int(row["completed_count"]),
        )
        for row in rows
    ]


def update_doctor_availability(doctor_id: int, is_available: bool) -> DoctorOut:
    """Toggle a doctor's or optometrist's OPD availability flag."""
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute("SELECT id FROM doctors WHERE id = %s FOR UPDATE", (doctor_id,))
        if not cursor.fetchone():
            raise ResourceNotFoundError(f"Doctor with id={doctor_id} not found")

        cursor.execute(
            "UPDATE doctors SET is_available = %s WHERE id = %s",
            (is_available, doctor_id),
        )

    doctors = list_doctors_with_live_counts()
    for doc in doctors:
        if doc.id == doctor_id:
            return doc
    raise ResourceNotFoundError(f"Doctor with id={doctor_id} not found")


def create_appointment(payload: AppointmentCreate) -> AppointmentOut:
    """Book an advance appointment with duplicate-slot and capacity protection."""
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute(
            """
            SELECT id, name, department, dept_code, room_number, daily_capacity, is_available
            FROM doctors
            WHERE id = %s
            FOR UPDATE
            """,
            (payload.doctor_id,),
        )
        doctor = cursor.fetchone()
        if not doctor:
            raise ResourceNotFoundError(f"Doctor with id={payload.doctor_id} not found")

        if not doctor["is_available"]:
            raise BusinessRuleViolationError(
                f"{doctor['name']} is currently marked unavailable for appointments."
            )

        if payload.appointment_date < date.today():
            raise BusinessRuleViolationError("Appointment date cannot be in the past.")

        cursor.execute(
            """
            SELECT COUNT(*) AS booked_count
            FROM appointments
            WHERE doctor_id = %s
              AND appointment_date = %s
              AND status IN ('BOOKED', 'CHECKED_IN')
            """,
            (payload.doctor_id, payload.appointment_date),
        )
        booked_count = int(cursor.fetchone()["booked_count"])
        if booked_count >= int(doctor["daily_capacity"]):
            raise BusinessRuleViolationError(
                f"{doctor['name']} has reached daily slot capacity ({doctor['daily_capacity']}) for {payload.appointment_date}."
            )

        patient_id = _upsert_patient(
            cursor,
            full_name=payload.full_name,
            phone=payload.phone,
            age=payload.age,
            gender=payload.gender,
        )

        slot_str = payload.slot_time.strftime("%H:%M:%S")
        cursor.execute(
            """
            SELECT id, patient_id
            FROM appointments
            WHERE doctor_id = %s
              AND appointment_date = %s
              AND slot_time = %s
              AND status IN ('BOOKED', 'CHECKED_IN')
            LIMIT 1
            """,
            (payload.doctor_id, payload.appointment_date, slot_str),
        )
        existing = cursor.fetchone()
        if existing:
            if existing["patient_id"] == patient_id:
                raise DuplicateConflictError(
                    "Duplicate booking: this patient already has an appointment with this doctor at that date and time."
                )
            raise DuplicateConflictError(
                "Time slot is already booked for this doctor. Please select another slot."
            )

        booking_code = _generate_booking_code(payload.appointment_date)
        try:
            cursor.execute(
                """
                INSERT INTO appointments (
                    booking_code, patient_id, doctor_id, appointment_date, slot_time, reason, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'BOOKED')
                """,
                (
                    booking_code,
                    patient_id,
                    payload.doctor_id,
                    payload.appointment_date,
                    slot_str,
                    payload.reason,
                ),
            )
        except MySQLError as exc:
            if exc.errno == errorcode.ER_DUP_ENTRY:
                raise DuplicateConflictError(
                    "Duplicate booking detected for this doctor, date, and time slot."
                ) from exc
            raise

        appointment_id = cursor.lastrowid
        cursor.execute(
            """
            SELECT
                a.id, a.booking_code, a.doctor_id, d.name AS doctor_name,
                d.department, d.dept_code, d.room_number,
                a.patient_id, p.full_name AS patient_name, p.phone AS patient_phone,
                p.age AS patient_age, p.gender AS patient_gender,
                a.appointment_date, a.slot_time, a.reason, a.status, a.created_at
            FROM appointments a
            INNER JOIN doctors d ON d.id = a.doctor_id
            INNER JOIN patients p ON p.id = a.patient_id
            WHERE a.id = %s
            """,
            (appointment_id,),
        )
        row = cursor.fetchone()
        return _row_to_appointment_out(row)


def list_appointments(
    *,
    appointment_date: Optional[date] = None,
    doctor_id: Optional[int] = None,
    phone: Optional[str] = None,
    status: Optional[AppointmentStatus] = None,
) -> list[AppointmentOut]:
    """List appointments with optional filters."""
    conditions: list[str] = []
    params: list[Any] = []

    if appointment_date is not None:
        conditions.append("a.appointment_date = %s")
        params.append(appointment_date)
    if doctor_id is not None:
        conditions.append("a.doctor_id = %s")
        params.append(doctor_id)
    if phone:
        conditions.append("p.phone LIKE %s")
        params.append(f"%{phone.strip()}%")
    if status is not None:
        conditions.append("a.status = %s")
        params.append(status.value)

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    sql = f"""
        SELECT
            a.id, a.booking_code, a.doctor_id, d.name AS doctor_name,
            d.department, d.dept_code, d.room_number,
            a.patient_id, p.full_name AS patient_name, p.phone AS patient_phone,
            p.age AS patient_age, p.gender AS patient_gender,
            a.appointment_date, a.slot_time, a.reason, a.status, a.created_at
        FROM appointments a
        INNER JOIN doctors d ON d.id = a.doctor_id
        INNER JOIN patients p ON p.id = a.patient_id
        {where_sql}
        ORDER BY a.appointment_date ASC, a.slot_time ASC, a.id DESC
    """
    with db_cursor(dictionary=True, transactional=False) as cursor:
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()
    return [_row_to_appointment_out(row) for row in rows]


def cancel_appointment(appointment_id: int) -> AppointmentOut:
    """Cancel a BOOKED appointment."""
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute(
            "SELECT id, status FROM appointments WHERE id = %s FOR UPDATE",
            (appointment_id,),
        )
        appt = cursor.fetchone()
        if not appt:
            raise ResourceNotFoundError(f"Appointment with id={appointment_id} not found")
        if appt["status"] != AppointmentStatus.BOOKED.value:
            raise InvalidStateTransitionError(
                f"Cannot cancel appointment in '{appt['status']}' status."
            )

        cursor.execute(
            "UPDATE appointments SET status = 'CANCELLED' WHERE id = %s",
            (appointment_id,),
        )
        cursor.execute(
            """
            SELECT
                a.id, a.booking_code, a.doctor_id, d.name AS doctor_name,
                d.department, d.dept_code, d.room_number,
                a.patient_id, p.full_name AS patient_name, p.phone AS patient_phone,
                p.age AS patient_age, p.gender AS patient_gender,
                a.appointment_date, a.slot_time, a.reason, a.status, a.created_at
            FROM appointments a
            INNER JOIN doctors d ON d.id = a.doctor_id
            INNER JOIN patients p ON p.id = a.patient_id
            WHERE a.id = %s
            """,
            (appointment_id,),
        )
        return _row_to_appointment_out(cursor.fetchone())


def checkin_appointment(appointment_id: int, *, skip_optometry: bool = False) -> QueueTokenOut:
    """Check in a booked appointment into Stage 1 Optometry (or Stage 2 Doctor if optometrist-only/skipped)."""
    today = date.today()
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute(
            """
            SELECT
                a.id, a.doctor_id, a.patient_id, a.appointment_date, a.status, a.reason,
                d.role AS doctor_role, d.dept_code, d.is_available, d.name AS doctor_name,
                p.age AS patient_age
            FROM appointments a
            INNER JOIN doctors d ON d.id = a.doctor_id
            INNER JOIN patients p ON p.id = a.patient_id
            WHERE a.id = %s
            FOR UPDATE
            """,
            (appointment_id,),
        )
        appt = cursor.fetchone()
        if not appt:
            raise ResourceNotFoundError(f"Appointment with id={appointment_id} not found")

        if appt["status"] == AppointmentStatus.CHECKED_IN.value:
            raise DuplicateConflictError("Appointment has already been checked in.")
        if appt["status"] != AppointmentStatus.BOOKED.value:
            raise InvalidStateTransitionError(
                f"Cannot check in appointment with status '{appt['status']}'."
            )
        if appt["appointment_date"] != today:
            raise BusinessRuleViolationError(
                f"Appointment is scheduled for {appt['appointment_date']}, not today ({today})."
            )
        if not appt["is_available"]:
            raise BusinessRuleViolationError(
                f"{appt['doctor_name']} is currently unavailable for check-in."
            )

        selected_doc = {
            "id": appt["doctor_id"],
            "name": appt["doctor_name"],
            "role": appt.get("doctor_role", DoctorRole.OPHTHALMOLOGIST.value),
            "dept_code": appt["dept_code"],
            "is_available": appt["is_available"],
        }
        queue_stage, assigned_doc, target_doctor_id = _resolve_initial_stage(
            cursor,
            queue_date=today,
            selected_doctor=selected_doc,
            visit_type=VisitType.APPOINTMENT,
            skip_optometry=skip_optometry,
        )

        priority, is_senior = compute_priority(VisitType.APPOINTMENT, int(appt["patient_age"]))
        token_number, token_code = _next_department_token_number(
            cursor, today, assigned_doc["dept_code"]
        )

        cursor.execute(
            """
            INSERT INTO queue_tokens (
                queue_date, dept_code, token_number, token_code,
                queue_stage, doctor_id, target_doctor_id, parent_token_id,
                patient_id, appointment_id,
                visit_type, priority, is_senior, status, notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s, %s, %s, %s, %s, 'WAITING', %s)
            """,
            (
                today,
                assigned_doc["dept_code"],
                token_number,
                token_code,
                queue_stage.value,
                assigned_doc["id"],
                target_doctor_id,
                appt["patient_id"],
                appointment_id,
                VisitType.APPOINTMENT.value,
                priority,
                is_senior,
                appt["reason"] or "Appointment check-in",
            ),
        )
        token_id = cursor.lastrowid

        cursor.execute(
            "UPDATE appointments SET status = 'CHECKED_IN' WHERE id = %s",
            (appointment_id,),
        )

        token_row = _fetch_token_by_id(cursor, token_id)
        return _row_to_token_out(token_row)


def create_queue_token(payload: QueueTokenCreate) -> QueueTokenOut:
    """Register a walk-in or emergency patient into Stage 1 Optometry (or direct Stage 2 for emergencies)."""
    today = date.today()
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute(
            """
            SELECT id, name, role, dept_code, daily_capacity, is_available
            FROM doctors
            WHERE id = %s
            FOR UPDATE
            """,
            (payload.doctor_id,),
        )
        doctor = cursor.fetchone()
        if not doctor:
            raise ResourceNotFoundError(f"Doctor with id={payload.doctor_id} not found")

        if not doctor["is_available"]:
            raise BusinessRuleViolationError(
                f"{doctor['name']} is currently unavailable for OPD consultations."
            )

        # Enforce daily capacity for regular walk-ins against the selected doctor/clinic
        if payload.visit_type != VisitType.EMERGENCY:
            cursor.execute(
                """
                SELECT COUNT(*) AS issued_today
                FROM queue_tokens
                WHERE (doctor_id = %s OR target_doctor_id = %s)
                  AND queue_date = %s
                  AND status != 'SKIPPED'
                """,
                (payload.doctor_id, payload.doctor_id, today),
            )
            issued_today = int(cursor.fetchone()["issued_today"])
            if issued_today >= int(doctor["daily_capacity"]):
                raise BusinessRuleViolationError(
                    f"{doctor['name']} has reached today's capacity ({doctor['daily_capacity']}). Use EMERGENCY only for urgent cases."
                )

        patient_id = _upsert_patient(
            cursor,
            full_name=payload.full_name,
            phone=payload.phone,
            age=payload.age,
            gender=payload.gender,
        )

        # Prevent duplicate active WAITING/CALLING token for the same target clinic/doctor today
        cursor.execute(
            """
            SELECT token_code
            FROM queue_tokens
            WHERE patient_id = %s
              AND (doctor_id = %s OR target_doctor_id = %s)
              AND queue_date = %s
              AND status IN ('WAITING', 'CALLING')
            LIMIT 1
            """,
            (patient_id, payload.doctor_id, payload.doctor_id, today),
        )
        active_token = cursor.fetchone()
        if active_token:
            raise DuplicateConflictError(
                f"Patient already has active token {active_token['token_code']} in this clinic's queue today."
            )

        queue_stage, assigned_doc, target_doctor_id = _resolve_initial_stage(
            cursor,
            queue_date=today,
            selected_doctor=doctor,
            visit_type=payload.visit_type,
            skip_optometry=payload.skip_optometry,
            optometrist_id=payload.optometrist_id,
        )

        priority, is_senior = compute_priority(payload.visit_type, payload.age)
        token_number, token_code = _next_department_token_number(
            cursor, today, assigned_doc["dept_code"]
        )

        cursor.execute(
            """
            INSERT INTO queue_tokens (
                queue_date, dept_code, token_number, token_code,
                queue_stage, doctor_id, target_doctor_id, parent_token_id,
                patient_id, appointment_id,
                visit_type, priority, is_senior, status, notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s, NULL, %s, %s, %s, 'WAITING', %s)
            """,
            (
                today,
                assigned_doc["dept_code"],
                token_number,
                token_code,
                queue_stage.value,
                assigned_doc["id"],
                target_doctor_id,
                patient_id,
                payload.visit_type.value,
                priority,
                is_senior,
                payload.notes,
            ),
        )
        token_id = cursor.lastrowid
        token_row = _fetch_token_by_id(cursor, token_id)
        return _row_to_token_out(token_row)


def call_next_token(doctor_id: int) -> CallNextResponse:
    """Atomically complete current CALLING token (auto-forwarding Optometry -> Doctor) and call next."""
    today = date.today()
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute(
            "SELECT id, name, role, room_number FROM doctors WHERE id = %s FOR UPDATE",
            (doctor_id,),
        )
        doctor = cursor.fetchone()
        if not doctor:
            raise ResourceNotFoundError(f"Doctor with id={doctor_id} not found")

        # 1. Transition any currently CALLING token for this provider today -> COMPLETED
        cursor.execute(
            """
            SELECT id
            FROM queue_tokens
            WHERE doctor_id = %s AND queue_date = %s AND status = 'CALLING'
            FOR UPDATE
            """,
            (doctor_id, today),
        )
        current_calling = cursor.fetchone()
        completed_out: Optional[QueueTokenOut] = None
        forwarded_out: Optional[QueueTokenOut] = None

        if current_calling:
            cursor.execute(
                """
                UPDATE queue_tokens
                SET status = 'COMPLETED', completed_at = NOW()
                WHERE id = %s
                """,
                (current_calling["id"],),
            )
            completed_row = _fetch_token_by_id(cursor, current_calling["id"])
            forwarded_out = _forward_optometry_to_doctor(cursor, completed_row)
            completed_out = _row_to_token_out(completed_row, forwarded_token=forwarded_out)

        # 2. Select and lock the next highest-priority WAITING token
        cursor.execute(
            """
            SELECT id
            FROM queue_tokens
            WHERE doctor_id = %s
              AND queue_date = %s
              AND status = 'WAITING'
            ORDER BY priority ASC, created_at ASC, id ASC
            LIMIT 1
            FOR UPDATE
            """,
            (doctor_id, today),
        )
        next_waiting = cursor.fetchone()
        called_out: Optional[QueueTokenOut] = None

        if next_waiting:
            cursor.execute(
                """
                UPDATE queue_tokens
                SET status = 'CALLING', called_at = NOW()
                WHERE id = %s
                """,
                (next_waiting["id"],),
            )
            called_out = _row_to_token_out(_fetch_token_by_id(cursor, next_waiting["id"]))

        cursor.execute(
            """
            SELECT COUNT(*) AS remaining
            FROM queue_tokens
            WHERE doctor_id = %s AND queue_date = %s AND status = 'WAITING'
            """,
            (doctor_id, today),
        )
        remaining_waiting = int(cursor.fetchone()["remaining"])

        forward_note = (
            f" Forwarded to {forwarded_out.doctor_name} as {forwarded_out.token_code}."
            if forwarded_out
            else ""
        )
        if called_out and completed_out:
            message = f"Completed {completed_out.token_code}.{forward_note} Now calling {called_out.token_code}."
        elif called_out:
            message = f"Now calling {called_out.token_code} to {doctor['room_number']}."
        elif completed_out:
            message = f"Completed {completed_out.token_code}.{forward_note} No more patients waiting."
        else:
            message = "No patients currently calling or waiting."

        return CallNextResponse(
            doctor_id=doctor["id"],
            doctor_name=doctor["name"],
            doctor_role=DoctorRole(doctor.get("role", DoctorRole.OPHTHALMOLOGIST.value)),
            room_number=doctor["room_number"],
            completed_token=completed_out,
            forwarded_token=forwarded_out,
            called_token=called_out,
            remaining_waiting=remaining_waiting,
            message=message.strip(),
        )


def update_token_status(
    token_id: int,
    new_status: TokenStatus,
    notes: Optional[str] = None,
) -> QueueTokenOut:
    """Transition a queue token's status with strict validation and Optometry -> Doctor auto-forwarding."""
    with db_cursor(dictionary=True, transactional=True) as cursor:
        cursor.execute(
            """
            SELECT id, doctor_id, queue_date, queue_stage, target_doctor_id, status, notes
            FROM queue_tokens
            WHERE id = %s
            FOR UPDATE
            """,
            (token_id,),
        )
        token = cursor.fetchone()
        if not token:
            raise ResourceNotFoundError(f"Queue token with id={token_id} not found")

        current_status = TokenStatus(token["status"])
        if new_status == current_status:
            raise InvalidStateTransitionError(
                f"Token is already in '{current_status.value}' status."
            )

        allowed = ALLOWED_TOKEN_TRANSITIONS[current_status]
        if new_status not in allowed:
            raise InvalidStateTransitionError(
                f"Invalid status transition from '{current_status.value}' to '{new_status.value}'."
            )

        if new_status == TokenStatus.CALLING:
            cursor.execute(
                """
                SELECT token_code
                FROM queue_tokens
                WHERE doctor_id = %s
                  AND queue_date = %s
                  AND status = 'CALLING'
                  AND id != %s
                FOR UPDATE
                """,
                (token["doctor_id"], token["queue_date"], token_id),
            )
            existing_calling = cursor.fetchone()
            if existing_calling:
                raise BusinessRuleViolationError(
                    f"Doctor already has active CALLING token {existing_calling['token_code']}. Complete or skip it first."
                )

        updated_notes = notes.strip() if notes is not None and notes.strip() else token["notes"]

        if new_status == TokenStatus.CALLING:
            cursor.execute(
                """
                UPDATE queue_tokens
                SET status = 'CALLING', called_at = NOW(), completed_at = NULL, notes = %s
                WHERE id = %s
                """,
                (updated_notes, token_id),
            )
        elif new_status == TokenStatus.COMPLETED:
            cursor.execute(
                """
                UPDATE queue_tokens
                SET status = 'COMPLETED', completed_at = NOW(), notes = %s
                WHERE id = %s
                """,
                (updated_notes, token_id),
            )
        elif new_status == TokenStatus.WAITING:
            cursor.execute(
                """
                UPDATE queue_tokens
                SET status = 'WAITING', called_at = NULL, completed_at = NULL, notes = %s
                WHERE id = %s
                """,
                (updated_notes, token_id),
            )
        elif new_status == TokenStatus.SKIPPED:
            cursor.execute(
                """
                UPDATE queue_tokens
                SET status = 'SKIPPED', completed_at = NULL, notes = %s
                WHERE id = %s
                """,
                (updated_notes, token_id),
            )

        updated_row = _fetch_token_by_id(cursor, token_id)
        forwarded_out: Optional[QueueTokenOut] = None
        if new_status == TokenStatus.COMPLETED:
            forwarded_out = _forward_optometry_to_doctor(cursor, updated_row)

        return _row_to_token_out(updated_row, forwarded_token=forwarded_out)


def get_live_queue_board(
    *,
    doctor_id: Optional[int] = None,
    department: Optional[str] = None,
    queue_stage: Optional[QueueStage] = None,
) -> QueueBoardResponse:
    """Fetch today's live two-stage Eye OPD queue board with per-patient estimated wait time."""
    today = date.today()
    conditions = ["t.queue_date = %s"]
    params: list[Any] = [today]

    if doctor_id is not None:
        conditions.append("t.doctor_id = %s")
        params.append(doctor_id)
    if department:
        conditions.append("LOWER(d.department) = LOWER(%s)")
        params.append(department.strip())
    if queue_stage is not None:
        conditions.append("t.queue_stage = %s")
        params.append(queue_stage.value)

    where_sql = " AND ".join(conditions)
    sql = f"""
        SELECT
            t.id, t.queue_date, t.dept_code, t.token_number, t.token_code,
            t.queue_stage, t.doctor_id, d.name AS doctor_name, d.role AS doctor_role,
            d.department, d.room_number, d.avg_consult_mins,
            t.target_doctor_id, td.name AS target_doctor_name,
            td.department AS target_department, td.room_number AS target_room_number,
            t.parent_token_id,
            t.patient_id, p.full_name AS patient_name, p.phone AS patient_phone, p.age AS patient_age,
            t.appointment_id, t.visit_type, t.priority, t.is_senior, t.status, t.notes,
            t.called_at, t.completed_at, t.created_at
        FROM queue_tokens t
        INNER JOIN doctors d ON d.id = t.doctor_id
        LEFT JOIN doctors td ON td.id = t.target_doctor_id
        INNER JOIN patients p ON p.id = t.patient_id
        WHERE {where_sql}
        ORDER BY t.priority ASC, t.created_at ASC, t.id ASC
    """

    with db_cursor(dictionary=True, transactional=False) as cursor:
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()

    calling: list[QueueTokenOut] = []
    waiting: list[QueueTokenOut] = []
    skipped: list[QueueTokenOut] = []
    completed_count = 0

    for row in rows:
        if row["status"] == TokenStatus.CALLING.value:
            calling.append(_row_to_token_out(row, patients_ahead=0, estimated_wait_mins=0))

    doctor_waiting_pos: dict[int, int] = {}
    for row in rows:
        status_val = row["status"]
        if status_val == TokenStatus.WAITING.value:
            doc_id = row["doctor_id"]
            idx = doctor_waiting_pos.get(doc_id, 0)
            doctor_waiting_pos[doc_id] = idx + 1
            patients_ahead = idx
            est_wait = patients_ahead * int(row["avg_consult_mins"])
            waiting.append(
                _row_to_token_out(
                    row,
                    patients_ahead=patients_ahead,
                    estimated_wait_mins=est_wait,
                )
            )
        elif status_val == TokenStatus.SKIPPED.value:
            skipped.append(_row_to_token_out(row))
        elif status_val == TokenStatus.COMPLETED.value:
            completed_count += 1

    return QueueBoardResponse(
        queue_date=today,
        generated_at=datetime.now(),
        summary=BoardSummary(
            total_calling=len(calling),
            total_waiting=len(waiting),
            total_completed=completed_count,
            total_skipped=len(skipped),
        ),
        calling=calling,
        waiting=waiting,
        skipped=skipped,
    )


def lookup_patient_queue_tokens(
    *,
    token_code: Optional[str] = None,
    phone: Optional[str] = None,
) -> list[QueueTokenOut]:
    """Look up today's queue tokens (including completed Stage 1 Optometry & active Stage 2 Doctor)."""
    if not token_code and not phone:
        raise BusinessRuleViolationError("Provide either token_code or phone to look up queue status.")

    today = date.today()
    board = get_live_queue_board()
    active_by_id = {tok.id: tok for tok in (board.calling + board.waiting + board.skipped)}

    conditions = ["t.queue_date = %s"]
    params: list[Any] = [today]
    if token_code:
        conditions.append("UPPER(t.token_code) = UPPER(%s)")
        params.append(token_code.strip())
    elif phone:
        conditions.append("p.phone LIKE %s")
        params.append(f"%{phone.strip()}")

    sql = f"""
        SELECT
            t.id, t.queue_date, t.dept_code, t.token_number, t.token_code,
            t.queue_stage, t.doctor_id, d.name AS doctor_name, d.role AS doctor_role,
            d.department, d.room_number, d.avg_consult_mins,
            t.target_doctor_id, td.name AS target_doctor_name,
            td.department AS target_department, td.room_number AS target_room_number,
            t.parent_token_id,
            t.patient_id, p.full_name AS patient_name, p.phone AS patient_phone, p.age AS patient_age,
            t.appointment_id, t.visit_type, t.priority, t.is_senior, t.status, t.notes,
            t.called_at, t.completed_at, t.created_at
        FROM queue_tokens t
        INNER JOIN doctors d ON d.id = t.doctor_id
        LEFT JOIN doctors td ON td.id = t.target_doctor_id
        INNER JOIN patients p ON p.id = t.patient_id
        WHERE {' AND '.join(conditions)}
        ORDER BY t.created_at ASC, t.id ASC
    """
    with db_cursor(dictionary=True, transactional=False) as cursor:
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()

    results: list[QueueTokenOut] = []
    for row in rows:
        if row["id"] in active_by_id:
            results.append(active_by_id[row["id"]])
        else:
            results.append(_row_to_token_out(row))
    return results
