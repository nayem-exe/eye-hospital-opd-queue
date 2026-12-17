"""Domain-specific exceptions mapped cleanly to HTTP status codes."""


class DomainError(Exception):
    """Base error for business rule violations."""

    status_code: int = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class ResourceNotFoundError(DomainError):
    """Raised when a requested doctor, patient, appointment, or token does not exist."""

    status_code = 404


class InvalidStateTransitionError(DomainError):
    """Raised when a token or appointment status transition is not allowed."""

    status_code = 400


class BusinessRuleViolationError(DomainError):
    """Raised when capacity, availability, or duplicate-booking rules fail."""

    status_code = 400


class DuplicateConflictError(DomainError):
    """Raised on duplicate slot bookings or duplicate check-ins."""

    status_code = 409
