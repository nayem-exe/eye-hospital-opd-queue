-- Realistic seed data for VisionCare Eye Hospital (Ophthalmology OPD & Queue System)
-- Uses CURDATE() so seeded appointments & live queue tokens are immediately active today.

USE hospital_opd;

INSERT INTO doctors (id, name, department, dept_code, room_number, avg_consult_mins, daily_capacity, is_available)
VALUES
    (1, 'Dr. Ayesha Rahman',     'Cataract & Anterior Segment',     'CAT', 'EYE-101', 12, 35, TRUE),
    (2, 'Dr. Tariq Hasan',       'Retina & Vitreous',               'RET', 'EYE-201', 15, 25, TRUE),
    (3, 'Dr. Nusrat Jahan',      'Glaucoma Clinic',                 'GLC', 'EYE-202', 15, 25, TRUE),
    (4, 'Dr. Farhana Chowdhury', 'Cornea & LASIK',                  'COR', 'EYE-103', 12, 28, TRUE),
    (5, 'Dr. Kabir Ahmed',       'Pediatric Ophthalmology & Squint','PED', 'EYE-105', 12, 30, TRUE),
    (6, 'Optom. Mahbub Alam',    'Optometry & Refraction',          'OPT', 'EYE-102',  8, 50, TRUE)
ON DUPLICATE KEY UPDATE
    name = VALUES(name),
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
    (1, 'EYE-2026-0001', 2, 1, CURDATE(), '10:00:00', '[OU] Post-op phaco cataract follow-up',           'CHECKED_IN'),
    (2, 'EYE-2026-0002', 3, 4, CURDATE(), '10:30:00', '[OD] LASIK corneal topography evaluation',        'BOOKED'),
    (3, 'EYE-2026-0003', 4, 3, CURDATE(), '11:00:00', '[OU] Elevated IOP & visual field review',         'CHECKED_IN'),
    (4, 'EYE-2026-0004', 6, 5, CURDATE(), '11:30:00', '[OS] Pediatric amblyopia & squint assessment',    'BOOKED'),
    (5, 'EYE-2026-0005', 7, 2, CURDATE(), '12:00:00', '[OU] Annual diabetic retinopathy screening',      'BOOKED'),
    (6, 'EYE-2026-0006', 5, 6, CURDATE(), '12:30:00', '[OU] Blurry distance vision & glasses check',     'BOOKED')
ON DUPLICATE KEY UPDATE
    reason = VALUES(reason),
    status = VALUES(status);

-- Initialize daily token counters for seeded tokens
INSERT INTO daily_token_counters (queue_date, dept_code, last_seq)
VALUES
    (CURDATE(), 'CAT', 2),
    (CURDATE(), 'RET', 2),
    (CURDATE(), 'GLC', 1)
ON DUPLICATE KEY UPDATE
    last_seq = GREATEST(last_seq, VALUES(last_seq));

-- Seed live Eye OPD queue tokens for today
INSERT INTO queue_tokens (
    id, queue_date, dept_code, token_number, token_code,
    doctor_id, patient_id, appointment_id,
    visit_type, priority, is_senior, status, notes, called_at, created_at
)
VALUES
    (1, CURDATE(), 'CAT', 1, 'CAT-001', 1, 2, 1,    'APPOINTMENT', 2, FALSE, 'CALLING', '[OU] Post-op phaco cataract follow-up', NOW(), DATE_SUB(NOW(), INTERVAL 25 MINUTE)),
    (2, CURDATE(), 'CAT', 2, 'CAT-002', 1, 1, NULL, 'WALK_IN',     2, TRUE,  'WAITING', '[OU] Senior citizen progressive cloudy vision', NULL, DATE_SUB(NOW(), INTERVAL 12 MINUTE)),
    (3, CURDATE(), 'RET', 1, 'RET-001', 2, 5, NULL, 'WALK_IN',     3, FALSE, 'CALLING', '[OU] Floaters & dilated fundus exam', NOW(), DATE_SUB(NOW(), INTERVAL 18 MINUTE)),
    (4, CURDATE(), 'RET', 2, 'RET-002', 2, 1, NULL, 'EMERGENCY',   1, TRUE,  'WAITING', '[OS] Sudden flashes & curtain vision loss (retinal triage)', NULL, DATE_SUB(NOW(), INTERVAL 5 MINUTE)),
    (5, CURDATE(), 'GLC', 1, 'GLC-001', 3, 4, 3,    'APPOINTMENT', 2, TRUE,  'WAITING', '[OU] Senior glaucoma IOP check-in', NULL, DATE_SUB(NOW(), INTERVAL 10 MINUTE))
ON DUPLICATE KEY UPDATE
    notes = VALUES(notes),
    status = VALUES(status);
