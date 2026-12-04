"""Domain errors. The API turns these into {"error", "message", "detail"} bodies (Section 12).

The three 409 cases are deliberately separate codes so the caller knows which one it hit.
"""

from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    INVALID_INPUT = "INVALID_INPUT"  # 400/422
    NOT_FOUND = "NOT_FOUND"  # 404, never substitute a valid id
    FORBIDDEN = "FORBIDDEN"  # 403
    APPROVAL_MISSING = "APPROVAL_MISSING"  # 409
    INVALID_TRANSITION = "INVALID_TRANSITION"  # 409
    RECENT_HUMAN_CHANGE = "RECENT_HUMAN_CHANGE"  # 409
    VERIFICATION_MISSING = "VERIFICATION_MISSING"  # 409
    CONTROLLER_CONFLICT = "CONTROLLER_CONFLICT"  # 409, self-heal owns the object
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"  # 503, reasoning or telemetry down


class DomainError(Exception):
    def __init__(self, code: ErrorCode, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail

    def to_body(self) -> dict[str, str]:
        return {"error": self.code.value, "message": self.message, "detail": self.detail}
