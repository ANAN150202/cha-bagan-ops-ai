"""R1: the three exclusion rules (canary-route, mesh-local-rate-limit, retried-attempt).

Each rule is a small object that says which requests it matches and why. Which rules
are on, and in what order, comes from config/platform.toml [exclusions], never from code.

Owner: Arafat.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from core.model.config import PlatformConfig
from core.model.errors import DomainError, ErrorCode
from core.model.records import RequestObservation


@dataclass(frozen=True)
class ExclusionRule:
    id: str
    reason: str  # shown to the operator next to the count it removed
    condition: str  # the field test, in words
    matches: Callable[[RequestObservation], bool]


# The rules defined by Decision 1 of the statement. Names match the organizers' test cases.
RULES: dict[str, ExclusionRule] = {
    "canary-route": ExclusionRule(
        id="canary-route",
        reason="traffic matched by an active canary route",
        condition="is_canary = true",
        matches=lambda r: r.is_canary,
    ),
    "mesh-local-rate-limit": ExclusionRule(
        id="mesh-local-rate-limit",
        reason="rejected by the mesh's local rate limiter before the application saw it",
        condition="mesh_rejected = true",
        matches=lambda r: r.mesh_rejected,
    ),
    "retried-attempt": ExclusionRule(
        id="retried-attempt",
        # The mesh only retries a failed attempt, so attempt 2+ belongs to a request
        # that already counts as failed. Counting it again would double-charge the budget.
        reason="retried attempt of a request that already counts as failed",
        condition="attempt_number > 1",
        matches=lambda r: r.attempt_number > 1,
    ),
}


def enabled_rules(config: PlatformConfig) -> list[ExclusionRule]:
    """Rules switched on in config, in config order. An unknown rule name is an error."""
    rules = []
    for name, enabled in config.exclusions.items():
        if name not in RULES:
            raise DomainError(
                ErrorCode.INVALID_INPUT,
                f"Unknown exclusion rule {name!r} in config.",
                f"Known rules: {', '.join(RULES)}.",
            )
        if enabled:
            rules.append(RULES[name])
    return rules


def apply_rules(requests: list[RequestObservation],
                rules: list[ExclusionRule]) -> tuple[list[RequestObservation], dict[str, int]]:
    """Remove matching requests. Returns (kept requests, count removed by each rule).

    Rules run in order; a request removed by an earlier rule is not counted again.
    """
    removed = {rule.id: 0 for rule in rules}
    kept = []
    for req in requests:
        for rule in rules:
            if rule.matches(req):
                removed[rule.id] += 1
                break
        else:
            kept.append(req)
    return kept, removed
