"""Pydantic v2 request and response schemas for VisionCare Eye Hospital OPD Queue System."""

from datetime import date, datetime, time
from enum import Enum
import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class Gender(str, Enum):
    MALE = "MALE"
    FEMALE = "FEMALE"
    OTHER = "OTHER"


class DoctorRole(str, Enum):
    OPHTHALMOLOGIST = "OPHTHALMOLOGIST"
    OPTOMETRIST = "OPTOMETRIST"


class QueueStage(str, Enum):
    OPTOMETRY = "OPTOMETRY"
    DOCTOR = "DOCTOR"


class VisitType(str, Enum):
    EMERGENCY = "EMERGENCY"
    APPOINTMENT = "APPOINTMENT"
    WALK_IN = "WALK_IN"


class AppointmentStatus(str, Enum):
    BOOKED = "BOOKED"
    CHECKED_IN = "CHECKED_IN"
    CANCELLED = "CANCELLED"
    NO_SHOW = "NO_SHOW"


class TokenStatus(str, Enum):
    WAITING = "WAITING"
    CALLING = "CALLING"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"


def normalize_phone(raw_phone: str) -> str:
    """Normalize phone number by stripping spaces, dashes, and parentheses."""
    cleaned = re.sub(r"[\s\-()]+", "", raw_phone.strip())
    if not re.fullmatch(r"\+?\d{7,15}", cleaned):
        raise ValueError("Phone must contain 7 to 15 digits (optional leading '+')")
    return cleaned


class DoctorOut(BaseModel):
    id: int
    name: str
    role: DoctorRole = DoctorRole.OPHTHALMOLOGIST
    department: str
    dept_code: str
    room_number: str
    avg_consult_mins: int
    daily_capacity: int
    is_available: bool
    waiting_count: int = 0
    calling_count: int = 0
    completed_count: int = 0


class DoctorAvailabilityUpdate(BaseModel):
    is_available: bool


class PatientPayload(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=7, max_length=20)
    age: int = Field(..., ge=0, le=120)
    gender: Gender = Gender.OTHER

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        stripped = " ".join(value.strip().split())
        if len(stripped) < 2:
            raise ValueError("Patient full_name must be at least 2 characters")
        return stripped

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        return normalize_phone(value)


class AppointmentCreate(PatientPayload):
    doctor_id: int = Field(..., gt=0)
    appointment_date: date
    slot_time: time
    reason: Optional[str] = Field(default=None, max_length=255)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class AppointmentOut(BaseModel):
    id: int
    booking_code: str
    doctor_id: int
    doctor_name: str
    department: str
    dept_code: str
    room_number: str
    patient_id: int
    patient_name: str
    patient_phone: str
    patient_age: int
    patient_gender: Gender
    appointment_date: date
    slot_time: str
    reason: Optional[str] = None
    status: AppointmentStatus
    created_at: datetime


class QueueTokenCreate(PatientPayload):
    doctor_id: int = Field(..., gt=0)
    visit_type: VisitType = VisitType.WALK_IN
    notes: Optional[str] = Field(default=None, max_length=255)
    optometrist_id: Optional[int] = Field(default=None, gt=0)
    skip_optometry: bool = False

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class TokenStatusUpdate(BaseModel):
    status: TokenStatus
    notes: Optional[str] = Field(default=None, max_length=255)


class QueueTokenOut(BaseModel):
    id: int
    queue_date: date
    dept_code: str
    token_number: int
    token_code: str
    queue_stage: QueueStage = QueueStage.DOCTOR
    doctor_id: int
    doctor_name: str
    doctor_role: DoctorRole = DoctorRole.OPHTHALMOLOGIST
    department: str
    room_number: str
    avg_consult_mins: int
    target_doctor_id: Optional[int] = None
    target_doctor_name: Optional[str] = None
    target_department: Optional[str] = None
    target_room_number: Optional[str] = None
    parent_token_id: Optional[int] = None
    patient_id: int
    patient_name: str
    patient_phone: str
    patient_age: int
    appointment_id: Optional[int] = None
    visit_type: VisitType
    priority: int
    is_senior: bool
    status: TokenStatus
    notes: Optional[str] = None
    called_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime
    patients_ahead: Optional[int] = None
    estimated_wait_mins: Optional[int] = None
    forwarded_token: Optional["QueueTokenOut"] = None


class CallNextResponse(BaseModel):
    doctor_id: int
    doctor_name: str
    doctor_role: DoctorRole = DoctorRole.OPHTHALMOLOGIST
    room_number: str
    completed_token: Optional[QueueTokenOut] = None
    forwarded_token: Optional[QueueTokenOut] = None
    called_token: Optional[QueueTokenOut] = None
    remaining_waiting: int
    message: str


class BoardSummary(BaseModel):
    total_calling: int
    total_waiting: int
    total_completed: int
    total_skipped: int


class QueueBoardResponse(BaseModel):
    queue_date: date
    generated_at: datetime
    summary: BoardSummary
    calling: list[QueueTokenOut]
    waiting: list[QueueTokenOut]
    skipped: list[QueueTokenOut]


class HealthResponse(BaseModel):
    status: str
    database: str
    app_name: str
