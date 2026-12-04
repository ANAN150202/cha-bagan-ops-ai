"""Safety entry points for planning and the safety chain. Owner: Shihab."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from core.model.config import PlatformConfig
from core.model.incident import Attribution, AutonomyLevel, BlastRadius, Plan, ProposedAction, Verdict
from core.model.records import ConfigRevision


@dataclass(frozen=True)
class SafetyContext:
    """Everything the guards need to decide about one action."""

    now: datetime
    target_revision: ConfigRevision | None  # the change the action would undo, if any
    self_heal_enabled: bool
    in_sync_window: bool
    autonomy: AutonomyLevel
    approved_by: str | None  # named human who approved this exact action, if any
    actions_this_hour: int


def plan_ladder(incident_id: str, attribution: Attribution, radius: BlastRadius,
                config: PlatformConfig) -> Plan:
    """R4: ordered ladder plan; every action has idempotency, reversibility and blast radius."""
    raise NotImplementedError


def safety_chain(action: ProposedAction, context: SafetyContext, config: PlatformConfig) -> Verdict:
    """R4/R5: run every guard in order; each refusal names the guard and the reason.

    Order: human recency, emergency pattern, self-heal ownership, sync window,
    idempotency, blast radius, autonomy level, approval.
    """
    raise NotImplementedError
