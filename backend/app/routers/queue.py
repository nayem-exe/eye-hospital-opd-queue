"""Live OPD queue token registration, atomic call-next, status updates, and TV board endpoints."""

from typing import Optional

from fastapi import APIRouter, Query, status

from app.schemas import (
    CallNextResponse,
    QueueBoardResponse,
    QueueStage,
    QueueTokenCreate,
    QueueTokenOut,
    TokenStatusUpdate,
)
from app.services import queue_service

router = APIRouter(prefix="/api/queue", tags=["Queue"])


@router.post("/tokens", response_model=QueueTokenOut, status_code=status.HTTP_201_CREATED)
def register_queue_token(payload: QueueTokenCreate) -> QueueTokenOut:
    """Register a walk-in or emergency patient and issue a daily department-prefixed token."""
    return queue_service.create_queue_token(payload)


@router.post("/doctors/{doctor_id}/call-next", response_model=CallNextResponse)
def call_next_patient(doctor_id: int) -> CallNextResponse:
    """Atomically complete current CALLING token and call the next priority WAITING token."""
    return queue_service.call_next_token(doctor_id)


@router.patch("/tokens/{token_id}/status", response_model=QueueTokenOut)
def update_token_status(token_id: int, payload: TokenStatusUpdate) -> QueueTokenOut:
    """Transition a queue token to SKIPPED, COMPLETED, WAITING (re-queue), or CALLING."""
    return queue_service.update_token_status(
        token_id=token_id,
        new_status=payload.status,
        notes=payload.notes,
    )


@router.get("/board", response_model=QueueBoardResponse)
def get_queue_board(
    doctor_id: Optional[int] = Query(default=None, gt=0),
    department: Optional[str] = Query(default=None),
    queue_stage: Optional[QueueStage] = Query(default=None),
) -> QueueBoardResponse:
    """Return currently calling tokens, priority-ordered waiting queue, and wait-time estimates."""
    return queue_service.get_live_queue_board(
        doctor_id=doctor_id,
        department=department,
        queue_stage=queue_stage,
    )


@router.get("/lookup", response_model=list[QueueTokenOut])
def lookup_queue_status(
    token_code: Optional[str] = Query(default=None),
    phone: Optional[str] = Query(default=None),
) -> list[QueueTokenOut]:
    """Look up live queue position and estimated wait time by token code or phone number."""
    return queue_service.lookup_patient_queue_tokens(token_code=token_code, phone=phone)
