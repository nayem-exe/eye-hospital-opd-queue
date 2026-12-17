# VisionCare Eye Hospital — Appointment & OPD Queue System

A full-stack **Eye Hospital Appointment & Ophthalmology Outpatient Department (OPD) Queue System** built with **FastAPI**, **Pydantic v2**, **raw parameterized MySQL 8.x SQL (`mysql-connector-python`)**, **uv**, and **React (Vite + Tailwind CSS)**.

Tailored for real eye hospital operations—covering a **two-stage OPD queue** (**Stage 1: Optometry Workup** → **Stage 2: Specialist Ophthalmologist Consultation**), sub-specialty clinics (**Cataract**, **Retina**, **Glaucoma**, **Cornea & LASIK**, **Pediatric Eye & Squint**, and **Optometry & Refraction**), affected-eye triage tagging (`OD` / `OS` / `OU`), ocular emergency fast-tracking, and **pupil-dilation hold & re-queue** workflows.

Designed to demonstrate strong backend engineering fundamentals: explicit SQL transactions, pessimistic row locking (`SELECT ... FOR UPDATE`), MySQL 8.x generated-column uniqueness guards, composite indexes, finite-state transitions, and clean layered architecture without ORM magic.

---

## Architecture & Directory Layout

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app, lifespan MySQL pool, CORS, error handlers
│   │   ├── config.py                # Pydantic Settings (.env)
│   │   ├── db.py                    # MySQLConnectionPool & explicit transaction context manager
│   │   ├── exceptions.py            # Domain errors mapped cleanly to HTTP 400/404/409
│   │   ├── schemas.py               # Pydantic v2 validation & DTOs
│   │   ├── services/
│   │   │   └── queue_service.py     # Parameterized SQL queries, priority engine, call-next TX
│   │   └── routers/
│   │       ├── doctors.py           # Doctor live load & availability toggle
│   │       ├── appointments.py      # Booking, search, cancellation, check-in
│   │       └── queue.py             # Walk-in/emergency tokens, call-next, status, TV board, lookup
│   ├── sql/
│   │   ├── schema.sql               # MySQL 8.x DDL, FKs, generated guards, composite indexes
│   │   └── seed.sql                 # Realistic departments, doctors, patients, & live today queue
│   ├── tests/
│   │   └── test_queue.py            # Automated pytest suite (in-memory SQL harness + live MySQL mark)
│   ├── .env.example
│   ├── pyproject.toml               # uv project & dependency lock
│   └── requirements.txt             # Exported via `uv export` for pip compatibility
├── frontend/
│   ├── src/
│   │   ├── api.js                   # Typed fetch wrapper for FastAPI endpoints
│   │   ├── App.jsx                  # Role-switcher shell & 5-second live polling
│   │   └── components/
│   │       ├── PatientBookingTab.jsx
│   │       ├── ReceptionDeskTab.jsx
│   │       ├── DoctorConsoleTab.jsx
│   │       ├── WaitingRoomBoardTab.jsx
│   │       └── PriorityBadge.jsx
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
└── scripts/
    ├── setup_db.sh                  # One-command MySQL 8.x schema + seed setup
    └── dev.sh                       # Concurrent FastAPI + Vite launcher
```

---

## Prerequisites (Ubuntu / Linux)

- **Python 3.11+** and **[uv](https://docs.astral.sh/uv/)** (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- **MySQL 8.x** (`sudo apt update && sudo apt install -y mysql-server`)
- **Node.js 20+** and **npm**

---

## Quick Start

### 1. Initialize MySQL 8.x Database

Ensure MySQL is running (`sudo systemctl start mysql`), then initialize the schema and seed data in one command:

```bash
chmod +x scripts/setup_db.sh scripts/dev.sh
MYSQL_PWD=your_root_password ./scripts/setup_db.sh
```

Or run manually:

```bash
mysql -u root -p < backend/sql/schema.sql
mysql -u root -p < backend/sql/seed.sql
```

### 2. Configure & Install Backend with `uv`

```bash
cd backend
cp .env.example .env
uv sync
```

*(Optional `pip` fallback: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`)*

### 3. Install Frontend Dependencies

```bash
cd frontend
npm install
```

### 4. Run Both Servers

From the repository root:

```bash
./scripts/dev.sh
```

- **Frontend UI:** http://localhost:5173
- **FastAPI Swagger Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/api/health

---

## Running Automated Tests (`pytest`)

The test suite includes fast unit/API tests (that run without a live MySQL daemon) plus an optional `@pytest.mark.mysql` integration test.

```bash
# Run core unit & FastAPI endpoint tests
cd backend
uv run pytest -v

# Run against a live MySQL 8.x test database
mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS hospital_opd_test;"
mysql -u root -p hospital_opd_test < backend/sql/schema.sql
mysql -u root -p hospital_opd_test < backend/sql/seed.sql
RUN_MYSQL_TESTS=1 DB_NAME=hospital_opd_test uv run pytest -v
```

---

## API Endpoint Summary

| Method & Path | Purpose | Key Rules / Status Codes |
| :--- | :--- | :--- |
| `GET /api/health` | API & MySQL pool health check | `200` |
| `GET /api/doctors` | List doctors with live `WAITING`, `CALLING`, `COMPLETED` counts | Uses SQL `LEFT JOIN` + `GROUP BY` |
| `PATCH /api/doctors/{id}/availability` | Toggle doctor OPD availability | `200`, `404` |
| `POST /api/appointments` | Book advance appointment (upserts patient by phone) | `201`, `400`, `404`, `409` duplicate slot |
| `GET /api/appointments` | Filter appointments by date, doctor, phone, or status | `200` |
| `PATCH /api/appointments/{id}/cancel` | Cancel a `BOOKED` appointment (frees time slot) | `200`, `400`, `404` |
| `POST /api/appointments/{id}/checkin` | Check in appointment & issue priority `P2` token | `201`, `400`, `404`, `409` |
| `POST /api/queue/tokens` | Register `WALK_IN` or `EMERGENCY` token | `201`, `400`, `404`, `409` |
| `POST /api/queue/doctors/{id}/call-next` | Atomic `CALLING -> COMPLETED` and next `WAITING -> CALLING` | Explicit MySQL TX + `FOR UPDATE` |
| `PATCH /api/queue/tokens/{id}/status` | Transition token (`SKIPPED`, `COMPLETED`, `WAITING`, `CALLING`) | `200`, `400` invalid transition, `404`, `422` |
| `GET /api/queue/board` | Live `CALLING`, ordered `WAITING` with ETA, and `SKIPPED` | `estimated_wait_mins = ahead * avg_consult_mins` |
| `GET /api/queue/lookup` | Patient self-service lookup by `token_code` or `phone` | `200`, `400` |

---

## Resume-Ready Engineering Talking Points

1. **Pessimistic Locking & Atomic Queue Advancement:** `POST /api/queue/doctors/{doctor_id}/call-next` runs inside `START TRANSACTION ... COMMIT/ROLLBACK`, locks the doctor row and candidate `WAITING` row with `SELECT ... ORDER BY priority ASC, created_at ASC, id ASC LIMIT 1 FOR UPDATE`, preventing two concurrent reception/doctor clicks from calling the same patient.
2. **MySQL 8.x Generated-Column Partial Unique Indexes:**
   - `appointments.active_slot_flag` is `1` only for `BOOKED`/`CHECKED_IN` and `NULL` for `CANCELLED`, allowing `UNIQUE KEY uq_active_doctor_slot` to block double-booking while permitting re-booking of cancelled slots.
   - `queue_tokens.active_calling_flag` guarantees at the database layer that at most **one** patient per doctor per day can be in `CALLING` state (`uq_one_calling_per_doctor_day`).
3. **Race-Free Daily Token Sequencing:** `daily_token_counters` uses `INSERT IGNORE` + `SELECT ... FOR UPDATE` + `UPDATE` inside the registration transaction so concurrent walk-ins never collide on `CAT-001` / `RET-001` / `GLC-001`.
4. **Composite Index Design:** `idx_queue_live_order (doctor_id, queue_date, status, priority, created_at, id)` aligns directly with the `WHERE` + `ORDER BY` clauses of `call-next` and the live board query.

---

## Eye Hospital Domain Workflows & Enhancements Beyond the Base Spec

### Eye Hospital Sub-Specialties & Two-Stage Queue Flow
- **Clinics:** Cataract & Anterior Segment (`CAT`), Retina & Vitreous (`RET`), Glaucoma Clinic (`GLC`), Cornea & LASIK (`COR`), Pediatric Ophthalmology & Squint (`PED`), and Optometry & Refraction (`OPT`).
- **Two-Stage Queue (`OPTOMETRY -> DOCTOR`):** Patients visiting a specialist Ophthalmologist enter **Stage 1 (`OPTOMETRY`)** first (load-balanced across available Optometrists). When Optometry completes the workup (passing VA/IOP notes), the backend transactionally issues their **Stage 2 (`DOCTOR`)** queue token (`CAT-001`, `RET-001`, etc.) linked via `parent_token_id`.
- **Affected-Eye Tagging (`OD` / `OS` / `OU`):** Patient Booking and Reception Triage include quick-select laterality buttons and common eye-complaint presets.
- **Pupil Dilation Hold & Re-Queue:** Optometrists/Doctors can click **Hold for Dilation** (`CALLING -> SKIPPED` with dilation notes), and Reception can one-click **Re-queue** (`SKIPPED -> WAITING`) once pupils are dilated (~20 mins).
- **Ocular Emergency Fast-Track:** Retinal detachment / chemical splash / acute trauma (`EMERGENCY`, Priority `P1`) bypasses `daily_capacity` and Stage 1 Optometry so critical patients go straight to the Specialist Doctor.

### Implemented Engineering Enhancements (Missing from Base Spec)
- **Atomic Daily Counter Table (`daily_token_counters`):** Computing `MAX(token_number) + 1` directly on `queue_tokens` suffers from race conditions under concurrent check-ins; a dedicated counter table locked with `FOR UPDATE` prevents `Duplicate entry` failures.
- **Appointment Listing & Cancellation (`GET /api/appointments`, `PATCH /api/appointments/{id}/cancel`):** Essential for the Reception Desk to locate bookings by phone/code and release slots when patients cancel.
- **Doctor Availability Toggle (`PATCH /api/doctors/{id}/availability`):** Lets doctors or reception pause intake during surgeries or breaks without deleting records.
- **Patient Self-Service Queue Lookup (`GET /api/queue/lookup`):** Allows patients to enter their phone or token code (`CAT-002`) to check patients ahead and live ETA.

### Recommended Next Iterations (Production Roadmap)
- **Real-Time Push (SSE / WebSockets):** Replace 5-second polling on the Waiting-Room TV Board with FastAPI Server-Sent Events (`StreamingResponse`) triggered on token mutations.
- **Audit Log Table (`token_events`):** Record every state change (`CREATED`, `CALLED`, `SKIPPED`, `REQUEUED`, `COMPLETED`, actor ID, timestamp) for hospital compliance and wait-time analytics.
- **Doctor Shift & Slot-Template Engine:** Generate valid time slots dynamically from doctor shift hours (`09:00–13:00`, `14:00–17:00`) and block slots in the past.
- **Role-Based Auth (JWT):** Protect `Reception Desk` and `Doctor Console` routes while keeping `Patient Booking` and `Waiting-Room TV Board` public/kiosk-accessible.
- **Docker Compose Setup:** Add a `docker-compose.yml` running `mysql:8.4`, FastAPI (`uvicorn`), and Nginx/Vite for zero-setup demos.
