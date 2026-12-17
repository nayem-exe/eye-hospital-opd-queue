"""Doctor and department capacity endpoints."""

from typing import Optional

from fastapi import APIRouter, Query

from app.schemas import DoctorAvailabilityUpdate, DoctorOut
from app.services import queue_service

router = APIRouter(prefix="/api/doctors", tags=["Doctors"])


@router.get("", response_model=list[DoctorOut])
def get_doctors(
    department: Optional[str] = Query(default=None, description="Filter by department name"),
) -> list[DoctorOut]:
    """List OPD doctors with today's live WAITING, CALLING, and COMPLETED counts."""
    return queue_service.list_doctors_with_live_counts(department=department)


@router.patch("/{doctor_id}/availability", response_model=DoctorOut)
def set_doctor_availability(
    doctor_id: int,
    payload: DoctorAvailabilityUpdate,
) -> DoctorOut:
    """Toggle whether a doctor is available for appointments and walk-ins."""
    return queue_service.update_doctor_availability(doctor_id, payload.is_available)
