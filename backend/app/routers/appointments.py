"""Advance appointment booking, listing, cancellation, and check-in endpoints."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Query, status

from app.schemas import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentStatus,
    QueueTokenOut,
)
from app.services import queue_service

router = APIRouter(prefix="/api/appointments", tags=["Appointments"])


@router.post("", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def book_appointment(payload: AppointmentCreate) -> AppointmentOut:
    """Book an advance OPD appointment with duplicate slot protection."""
    return queue_service.create_appointment(payload)


@router.get("", response_model=list[AppointmentOut])
def get_appointments(
    appointment_date: Optional[date] = Query(default=None),
    doctor_id: Optional[int] = Query(default=None, gt=0),
    phone: Optional[str] = Query(default=None),
    status_filter: Optional[AppointmentStatus] = Query(default=None, alias="status"),
) -> list[AppointmentOut]:
    """List appointments filtered by date, doctor, phone, or status."""
    return queue_service.list_appointments(
        appointment_date=appointment_date,
        doctor_id=doctor_id,
        phone=phone,
        status=status_filter,
    )


@router.patch("/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment(appointment_id: int) -> AppointmentOut:
    """Cancel an existing BOOKED appointment."""
    return queue_service.cancel_appointment(appointment_id)


@router.post(
    "/{appointment_id}/checkin",
    response_model=QueueTokenOut,
    status_code=status.HTTP_201_CREATED,
)
def checkin_appointment(
    appointment_id: int,
    skip_optometry: bool = Query(default=False, description="Fast-track directly to Doctor without Optometry workup"),
) -> QueueTokenOut:
    """Check in a booked appointment into Stage 1 Optometry (or Stage 2 Doctor)."""
    return queue_service.checkin_appointment(appointment_id, skip_optometry=skip_optometry)
