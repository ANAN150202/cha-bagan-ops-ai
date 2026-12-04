"""Allowed status transitions, taken from Section 9 of the problem statement.

Any transition not listed here is refused with INVALID_TRANSITION.
"""

from __future__ import annotations

from core.model.errors import DomainError, ErrorCode
from core.model.incident import Status

S = Status

ALLOWED: dict[Status, set[Status]] = {
    S.DETECTED: {S.ATTRIBUTING},
    S.ATTRIBUTING: {S.ATTRIBUTED, S.NEEDS_REVIEW},
    S.ATTRIBUTED: {S.PLANNING},
    S.NEEDS_REVIEW: {S.ATTRIBUTING},  # a reviewer supplied input
    S.PLANNING: {S.AWAITING_APPROVAL, S.EXECUTING, S.ESCALATED},
    S.AWAITING_APPROVAL: {S.EXECUTING, S.NEEDS_REVIEW, S.ESCALATED},  # approve, reject, timeout
    S.EXECUTING: {S.VERIFYING, S.ESCALATED},
    S.VERIFYING: {S.RESOLVED, S.PLANNING, S.ESCALATED},  # recovered, not recovered, failed
    S.ESCALATED: {S.PLANNING},  # a human resumes ownership
    S.RESOLVED: {S.ATTRIBUTING},  # reopened, original closure preserved
}


def check_transition(current: Status, target: Status) -> None:
    if target not in ALLOWED[current]:
        allowed = ", ".join(sorted(s.value for s in ALLOWED[current])) or "none"
        raise DomainError(
            ErrorCode.INVALID_TRANSITION,
            f"Cannot move from {current.value} to {target.value}.",
            f"Current status is {current.value}; allowed next: {allowed}.",
        )
