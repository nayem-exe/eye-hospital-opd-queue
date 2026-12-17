-- VisionCare Eye Hospital Appointment & Two-Stage OPD Queue System
-- Target: MySQL 8.x (InnoDB, utf8mb4)
-- Supports 2-stage Eye OPD flow: Stage 1 (OPTOMETRY workup) -> Stage 2 (DOCTOR consultation).

CREATE DATABASE IF NOT EXISTS hospital_opd
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE hospital_opd;

-- Drop in reverse dependency order for clean re-initialization
DROP TABLE IF EXISTS queue_tokens;
DROP TABLE IF EXISTS daily_token_counters;
DROP TABLE IF EXISTS appointments;
DROP TABLE IF EXISTS patients;
DROP TABLE IF EXISTS doctors;

-- 1. Doctors & Optometrists (OPD Providers)
CREATE TABLE doctors (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(120) NOT NULL,
    role ENUM('OPHTHALMOLOGIST', 'OPTOMETRIST') NOT NULL DEFAULT 'OPHTHALMOLOGIST',
    department VARCHAR(80) NOT NULL,
    dept_code VARCHAR(10) NOT NULL,
    room_number VARCHAR(20) NOT NULL,
    avg_consult_mins TINYINT UNSIGNED NOT NULL DEFAULT 10,
    daily_capacity SMALLINT UNSIGNED NOT NULL DEFAULT 30,
    is_available BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_doctors_room (room_number),
    KEY idx_doctors_department (department, is_available),
    KEY idx_doctors_role_available (role, is_available),
    KEY idx_doctors_dept_code (dept_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Patients (upserted by unique phone number)
CREATE TABLE patients (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    full_name VARCHAR(120) NOT NULL,
    phone VARCHAR(20) NOT NULL,
    age TINYINT UNSIGNED NOT NULL,
    gender ENUM('MALE', 'FEMALE', 'OTHER') NOT NULL DEFAULT 'OTHER',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_patients_phone (phone),
    KEY idx_patients_name (full_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Advance Appointments
CREATE TABLE appointments (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    booking_code VARCHAR(24) NOT NULL,
    patient_id BIGINT UNSIGNED NOT NULL,
    doctor_id BIGINT UNSIGNED NOT NULL,
    appointment_date DATE NOT NULL,
    slot_time TIME NOT NULL,
    reason VARCHAR(255) NULL,
    status ENUM('BOOKED', 'CHECKED_IN', 'CANCELLED', 'NO_SHOW') NOT NULL DEFAULT 'BOOKED',
    -- Generated guard: non-NULL only for active bookings so cancelled slots can be re-booked
    active_slot_flag TINYINT GENERATED ALWAYS AS (
        CASE WHEN status IN ('BOOKED', 'CHECKED_IN') THEN 1 ELSE NULL END
    ) STORED,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_appointments_booking_code (booking_code),
    UNIQUE KEY uq_active_doctor_slot (doctor_id, appointment_date, slot_time, active_slot_flag),
    UNIQUE KEY uq_active_patient_slot (doctor_id, appointment_date, slot_time, patient_id, active_slot_flag),
    KEY idx_appointments_doctor_date (doctor_id, appointment_date, status),
    KEY idx_appointments_patient_date (patient_id, appointment_date),
    CONSTRAINT fk_appointments_patient
        FOREIGN KEY (patient_id) REFERENCES patients (id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_appointments_doctor
        FOREIGN KEY (doctor_id) REFERENCES doctors (id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Atomic Daily Department Token Counters (prevents race conditions on OPT-001, CAT-001...)
CREATE TABLE daily_token_counters (
    queue_date DATE NOT NULL,
    dept_code VARCHAR(10) NOT NULL,
    last_seq INT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY (queue_date, dept_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Live Two-Stage Eye OPD Queue Tokens
CREATE TABLE queue_tokens (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    queue_date DATE NOT NULL,
    dept_code VARCHAR(10) NOT NULL,
    token_number INT UNSIGNED NOT NULL,
    token_code VARCHAR(20) NOT NULL,
    queue_stage ENUM('OPTOMETRY', 'DOCTOR') NOT NULL DEFAULT 'OPTOMETRY',
    doctor_id BIGINT UNSIGNED NOT NULL,
    target_doctor_id BIGINT UNSIGNED NULL,
    parent_token_id BIGINT UNSIGNED NULL,
    patient_id BIGINT UNSIGNED NOT NULL,
    appointment_id BIGINT UNSIGNED NULL,
    visit_type ENUM('EMERGENCY', 'APPOINTMENT', 'WALK_IN') NOT NULL,
    -- Deterministic priority: 1=EMERGENCY, 2=APPOINTMENT or senior (age >= 60), 3=WALK_IN
    priority TINYINT UNSIGNED NOT NULL,
    is_senior BOOLEAN NOT NULL DEFAULT FALSE,
    status ENUM('WAITING', 'CALLING', 'COMPLETED', 'SKIPPED') NOT NULL DEFAULT 'WAITING',
    notes VARCHAR(255) NULL,
    -- Generated guard: guarantees at most one CALLING token per provider per day at DB level
    active_calling_flag TINYINT GENERATED ALWAYS AS (
        CASE WHEN status = 'CALLING' THEN 1 ELSE NULL END
    ) STORED,
    called_at DATETIME NULL,
    completed_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_queue_daily_token_code (queue_date, token_code),
    UNIQUE KEY uq_queue_appointment_stage (appointment_id, queue_stage),
    UNIQUE KEY uq_queue_parent_token (parent_token_id),
    UNIQUE KEY uq_one_calling_per_doctor_day (doctor_id, queue_date, active_calling_flag),
    -- Composite covering index for priority call-next & waiting-board queries
    KEY idx_queue_live_order (doctor_id, queue_date, status, priority, created_at, id),
    KEY idx_queue_stage_date_status (queue_stage, queue_date, status),
    KEY idx_queue_patient_date (patient_id, queue_date),
    CONSTRAINT fk_queue_doctor
        FOREIGN KEY (doctor_id) REFERENCES doctors (id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_queue_target_doctor
        FOREIGN KEY (target_doctor_id) REFERENCES doctors (id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_queue_parent_token
        FOREIGN KEY (parent_token_id) REFERENCES queue_tokens (id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_queue_patient
        FOREIGN KEY (patient_id) REFERENCES patients (id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_queue_appointment
        FOREIGN KEY (appointment_id) REFERENCES appointments (id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
