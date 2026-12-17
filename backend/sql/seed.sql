-- Realistic seed data for VisionCare Eye Hospital (Two-Stage OPD: Optometry -> Specialist Doctor)
-- Uses CURDATE() so seeded appointments & live queue tokens are immediately active today.

USE hospital_opd;

INSERT INTO doctors (id, name, role, department, dept_code, room_number, avg_consult_mins, daily_capacity, is_available)
VALUES
    (1, 'Dr. Ayesha Rahman',     'OPHTHALMOLOGIST', 'Cataract & Anterior Segment',      'CAT', 'EYE-101', 12, 35, TRUE),
    (2, 'Dr. Tariq Hasan',       'OPHTHALMOLOGIST', 'Retina & Vitreous',                'RET', 'EYE-201', 15, 25, TRUE),
    (3, 'Dr. Nusrat Jahan',      'OPHTHALMOLOGIST', 'Glaucoma Clinic',                  'GLC', 'EYE-202', 15, 25, TRUE),
    (4, 'Dr. Farhana Chowdhury', 'OPHTHALMOLOGIST', 'Cornea & LASIK',                   'COR', 'EYE-103', 12, 28, TRUE),
    (5, 'Dr. Kabir Ahmed',       'OPHTHALMOLOGIST', 'Pediatric Ophthalmology & Squint', 'PED', 'EYE-105', 12, 30, TRUE),
    (6, 'Optom. Mahbub Alam',    'OPTOMETRIST',     'Optometry & Refraction',           'OPT', 'EYE-102',  8, 60, TRUE),
    (7, 'Optom. Sumaiya Akter',  'OPTOMETRIST',     'Optometry & Refraction',           'OPT', 'EYE-104',  8, 60, TRUE)
ON DUPLICATE KEY UPDATE
    name = VALUES(name),
    role = VALUES(role),
    department = VALUES(department),
    dept_code = VALUES(dept_code),
    room_number = VALUES(room_number),
    avg_consult_mins = VALUES(avg_consult_mins),
    daily_capacity = VALUES(daily_capacity),
    is_available = VALUES(is_available);

INSERT INTO patients (id, full_name, phone, age, gender)
VALUES
    (1, 'Md. Rafiqul Islam', '01711000101', 67, 'MALE'),
    (2, 'Sadia Afrin',       '01711000102', 29, 'FEMALE'),
    (3, 'Kamrul Hossain',    '01711000103', 42, 'MALE'),
    (4, 'Tahmina Begum',     '01711000104', 63, 'FEMALE'),
    (5, 'Arif Mahmud',       '01711000105', 35, 'MALE'),
    (6, 'Zayan Karim',       '01711000106',  7, 'MALE'),
    (7, 'Nadia Sultana',     '01711000107', 51, 'FEMALE')
ON DUPLICATE KEY UPDATE
    full_name = VALUES(full_name),
    age = VALUES(age),
    gender = VALUES(gender);

-- Seed today's Eye OPD appointments
INSERT INTO appointments (id, booking_code, patient_id, doctor_id, appointment_date, slot_time, reason, status)
VALUES
    (1, 'EYE-2026-0001', 2, 1, CURDATE(), '10:00:00', '[OU] Post-op phaco cataract follow-up',        'CHECKED_IN'),
    (2, 'EYE-2026-0002', 3, 4, CURDATE(), '10:30:00', '[OD] LASIK corneal topography evaluation',     'BOOKED'),
    (3, 'EYE-2026-0003', 4, 3, CURDATE(), '11:00:00', '[OU] Elevated IOP & visual field review',      'CHECKED_IN'),
    (4, 'EYE-2026-0004', 6, 5, CURDATE(), '11:30:00', '[OS] Pediatric amblyopia & squint assessment', 'BOOKED'),
    (5, 'EYE-2026-0005', 7, 2, CURDATE(), '12:00:00', '[OU] Annual diabetic retinopathy screening',   'BOOKED'),
    (6, 'EYE-2026-0006', 5, 6, CURDATE(), '12:30:00', '[OU] Blurry distance vision & glasses check',  'BOOKED')
ON DUPLICATE KEY UPDATE
    reason = VALUES(reason),
    status = VALUES(status);

-- Initialize daily token counters for seeded tokens
INSERT INTO daily_token_counters (queue_date, dept_code, last_seq)
VALUES
    (CURDATE(), 'OPT', 3),
    (CURDATE(), 'CAT', 1),
    (CURDATE(), 'RET', 1)
ON DUPLICATE KEY UPDATE
    last_seq = GREATEST(last_seq, VALUES(last_seq));

-- Seed live two-stage Eye OPD queue tokens:
-- 1) Sadia (Appt 1): Completed Stage 1 Optometry (OPT-001) -> now CALLING in Stage 2 Cataract (CAT-001)
-- 2) Tahmina (Appt 3, age 63): Currently CALLING in Stage 1 Optometry (OPT-002) -> next destination Dr. Nusrat (GLC)
-- 3) Arif (Walk-in): Currently WAITING in Stage 1 Optometry (OPT-003) -> next destination Dr. Tariq (RET)
-- 4) Md. Rafiqul (Emergency, age 67): Fast-tracked directly to Stage 2 Retina (RET-001)
-- 5) Zayan/Tahmina example: Also seed a completed OPT-002? No, OPT-002 is CALLING, and GLC-001 is waiting after optometry? Wait: keep parent_token_id valid!
INSERT INTO queue_tokens (
    id, queue_date, dept_code, token_number, token_code,
    queue_stage, doctor_id, target_doctor_id, parent_token_id,
    patient_id, appointment_id,
    visit_type, priority, is_senior, status, notes, called_at, completed_at, created_at
)
VALUES
    (1, CURDATE(), 'OPT', 1, 'OPT-001', 'OPTOMETRY', 6, 1, NULL, 2, 1,    'APPOINTMENT', 2, FALSE, 'COMPLETED', 'VA OD 6/9, OS 6/12, IOP 14 mmHg', DATE_SUB(NOW(), INTERVAL 35 MINUTE), DATE_SUB(NOW(), INTERVAL 22 MINUTE), DATE_SUB(NOW(), INTERVAL 45 MINUTE)),
    (2, CURDATE(), 'CAT', 1, 'CAT-001', 'DOCTOR',    1, 1, 1,    2, 1,    'APPOINTMENT', 2, FALSE, 'CALLING',   '[From Optometry OPT-001] VA OD 6/9, OS 6/12, IOP 14 mmHg', NOW(), NULL, DATE_SUB(NOW(), INTERVAL 22 MINUTE)),
    (3, CURDATE(), 'OPT', 2, 'OPT-002', 'OPTOMETRY', 6, 3, NULL, 4, 3,    'APPOINTMENT', 2, TRUE,  'CALLING',   '[OU] Elevated IOP & visual field review (pre-doctor workup)', NOW(), NULL, DATE_SUB(NOW(), INTERVAL 18 MINUTE)),
    (4, CURDATE(), 'OPT', 3, 'OPT-003', 'OPTOMETRY', 7, 2, NULL, 5, NULL, 'WALK_IN',     3, FALSE, 'WAITING',   '[OU] Floaters — preliminary refraction & vision check', NULL, NULL, DATE_SUB(NOW(), INTERVAL 10 MINUTE)),
    (5, CURDATE(), 'RET', 1, 'RET-001', 'DOCTOR',    2, 2, NULL, 1, NULL, 'EMERGENCY',   1, TRUE,  'WAITING',   '[OS] Sudden flashes & curtain vision loss (emergency fast-track)', NULL, NULL, DATE_SUB(NOW(), INTERVAL 5 MINUTE))
ON DUPLICATE KEY UPDATE
    notes = VALUES(notes),
    status = VALUES(status);
