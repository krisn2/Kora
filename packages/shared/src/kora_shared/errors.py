"""Domain exception hierarchy."""


class koraError(Exception):
    """Base error for all kora-py domain exceptions."""


class NotFoundError(koraError):
    """Raised when a requested entity does not exist or is outside org scope."""


class UnauthorizedError(koraError):
    """Raised on missing or invalid authentication credentials."""


class ForbiddenError(koraError):
    """Raised when an authenticated actor lacks permission."""


class ConflictError(koraError):
    """Raised on uniqueness or optimistic concurrency conflict."""


class ComplianceBlockedError(koraError):
    """Raised when a compliance gate refuses an outbound call or action."""

    def __init__(self, gate: str, reason: str) -> None:
        self.gate = gate
        self.reason = reason
        super().__init__(f"[{gate}] {reason}")


class ValidationError(koraError):
    """Raised on domain-level validation failure."""

