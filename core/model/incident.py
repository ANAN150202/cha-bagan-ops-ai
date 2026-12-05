"""Incident-side types: enums, analysis results, plans and history events.

These are the shapes every module passes to every other module. Change them
only by team agreement.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import datetime
from enum import Enum, IntEnum
from typing import Any


# ---------- Enums ----------

class Status(str, Enum):
    """Incident lifecycle, Section 9."""

    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    ATTRIBUTED = "ATTRIBUTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class Severity(str, Enum):
    SEV_1 = "SEV-1"  # user-visible failures burning budget above the page threshold
    SEV_2 = "SEV-2"  # degradation confined to a subset: canary, pod, route, internal dependency
    SEV_3 = "SEV-3"  # anomaly with no measured user-visible impact
    UNATTRIBUTED = "UNATTRIBUTED"  # anomaly, but evidence does not support a cause


class EventType(str, Enum):
    """History event types, Section 9."""

    INCIDENT_DETECTED = "incident_detected"
    INDICATOR_COMPUTED = "indicator_computed"
    CAUSE_ATTRIBUTED = "cause_attributed"
    CAUSE_DECLINED = "cause_declined"
    SEVERITY_CHANGED = "severity_changed"
    PLAN_PROPOSED = "plan_proposed"
    APPROVAL_REQUESTED = "approval_requested"
    ACTION_EXECUTED = "action_executed"
    ACTION_REPLAYED = "action_replayed"
    ACTION_REFUSED = "action_refused"
    RECOVERY_VERIFIED = "recovery_verified"
    INCIDENT_RESOLVED = "incident_resolved"
    INCIDENT_ESCALATED = "incident_escalated"
    AI_ANALYZED = "ai_analyzed"  # model answer accepted by the guardrails
    AI_REJECTED = "ai_rejected"  # model answer rejected, or the model unavailable: manual review
    AI_CORRECTED = "ai_corrected"  # an operator corrected the model's suggestion
    AGENT_STEP = "agent_step"  # one step of the bounded agent's trajectory (R15)
    AGENT_STOPPED = "agent_stopped"  # the agent finished, paused, escalated or was stopped
    AGENT_CORRECTED = "agent_corrected"  # an operator corrected the agent's attribution (reused later, R14)
    INJECTION_FLAGGED = "injection_flagged"  # suspected prompt injection found in the evidence (R16)
    KILL_SWITCH = "kill_switch"  # the kill switch was pressed or released
    AUTONOMY_CHANGED = "autonomy_changed"  # a person changed the platform's autonomy level
    CAUSE_REMOVED = "cause_removed"  # R12: the attributed change is no longer in effect
    SYMPTOM_RESOLVED = "symptom_resolved"  # R12: the indicator is back inside objective (one simulated reading; hold not observed)
    SYMPTOM_PERSISTS = "symptom_persists"  # R12: cause removed, symptom still present
    DATA_ARCHIVED = "data_archived"  # a person archived the audit log and started a new one (reset)
    OWNERSHIP_TAKEN = "ownership_taken"  # a person took over a running agent or resumed an escalated incident


class LadderLevel(IntEnum):
    """Recovery ladder, ordered least to most invasive (R4)."""

    RETRY_WITH_BACKOFF = 1
    REFRESH = 2
    CIRCUIT_BREAK = 3
    FALL_BACK = 4
    ROLL_BACK = 5
    QUARANTINE = 6
    ESCALATE = 7


class IdempotencyClass(str, Enum):
    IDEMPOTENT = "idempotent"
    NON_IDEMPOTENT = "non-idempotent"
    IRREVERSIBLE = "irreversible"


class AutonomyLevel(IntEnum):
    """Section 20."""

    L0_OBSERVE = 0
    L1_SUGGEST = 1
    L2_ACT_WITH_APPROVAL = 2
    L3_ACT_WITHIN_GUARDRAILS = 3


class FailureMode(str, Enum):
    """The causes that can sit behind a 5xx or 429 (R2, Appendix B, errata 7-8)."""

    POOL_OVERFLOW = "pool_overflow"  # UO
    HOST_EJECTION = "host_ejection"  # UH
    DEADLINE_EXCEEDED = "deadline_exceeded"  # UT, 504
    RETRY_LIMIT = "retry_limit"  # URX
    RATE_LIMITED = "rate_limited"  # RL, 429
    UPSTREAM_ERROR = "upstream_error"  # genuine application 5xx
    POD_CRASH = "pod_crash"  # UC from one replica in CrashLoopBackOff; the service is not the cause
    UNKNOWN = "unknown"


class Decision(str, Enum):
    ALLOW = "allow"
    NEEDS_APPROVAL = "needs_approval"
    REFUSE = "refuse"


# ---------- Observe (R1) ----------

@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class ExclusionResult:
    """What one exclusion rule removed, and the SLI you would get without it."""

    rule: str
    removed: int
    sli_without_rule: float
    explanation: str  # e.g. "removed 4,242 requests: rollout = canary"


@dataclass(frozen=True)
class SliResult:
    service: str
    window: Window
    total: int
    good: int
    sli: float
    raw_error_rate: float  # before any exclusion, for comparison
    exclusions: list[ExclusionResult]
    source: str  # "requests" or "metrics"


@dataclass(frozen=True)
class BurnTier:
    tier: int
    long_window_minutes: int
    short_window_minutes: int
    threshold: float
    long_burn: float | None  # None when there is no data for that window
    short_burn: float | None
    firing: bool


@dataclass(frozen=True)
class BurnResult:
    service: str
    objective: float
    single_window_burn: float  # shown beside the ladder for comparison
    tiers: list[BurnTier]
    budget_remaining: float  # fraction of the window's budget, 0..1
    budget_consumed: float = 0.0  # fraction of the budget this data consumed
    assumptions: list[str] = dc_field(default_factory=list)

    @property
    def firing_tiers(self) -> list[int]:
        return [t.tier for t in self.tiers if t.firing]


# ---------- Attribute (R2) ----------

@dataclass(frozen=True)
class Evidence:
    kind: str  # "metric", "log", "span" or "revision"
    ref_id: str  # must exist in the store; unknown ids are rejected
    note: str = ""


@dataclass(frozen=True)
class Attribution:
    declined: bool
    failure_mode: FailureMode
    object_kind: str | None = None
    object_name: str | None = None
    field: str | None = None
    previous_value: str | None = None
    current_value: str | None = None
    change_event: str | None = None  # commit sha or change record id
    evidence: list[Evidence] = dc_field(default_factory=list)
    ruled_out: list[str] = dc_field(default_factory=list)
    missing_evidence: list[str] = dc_field(default_factory=list)  # filled when declined
    narrative: str = ""


# ---------- Decide (R3, R4) ----------

@dataclass(frozen=True)
class RouteImpact:
    route: str
    requests: int  # user-visible requests on this route, after the exclusions
    errors: int
    error_rate: float
    raw_errors: int  # every failed row on this route, before the exclusions


@dataclass(frozen=True)
class BlastRadius:
    services: list[str]
    routes: list[str]
    user_visible_requests: int
    user_visible_error_rate: float
    internal_error_rate: float
    retry_amplification: float | None
    counters: dict[str, float] = dc_field(default_factory=dict)
    scope: str = "service"  # replica, route, service, multi-service or platform
    subset: str | None = None  # e.g. "canary" when the failures stay inside one subset
    pod: str | None = None  # the one replica, when the failures stay inside it
    roles: dict[str, str] = dc_field(default_factory=dict)  # why each service is in the set
    not_affected: list[str] = dc_field(default_factory=list)  # services left out, with the reason
    route_impact: list[RouteImpact] = dc_field(default_factory=list)
    user_visible_errors: int = 0
    internal_basis: str = ""  # how the internal rate was measured, in words
    load_amplification: float | None = None  # attempts sent / requests received
    budget_charged_rate: float = 0.0  # the rate charged to the error budget: always the user-visible one
    counter_refs: list[str] = dc_field(default_factory=list)  # metric ids the counters came from
    notes: list[str] = dc_field(default_factory=list)


@dataclass(frozen=True)
class ProposedAction:
    id: str
    ladder_level: LadderLevel
    action: str  # e.g. "roll_back"
    target: str  # e.g. "DestinationRule/ledger-service"
    params: dict[str, Any]
    idempotency_class: IdempotencyClass
    reversible: bool
    reversibility_note: str
    blast_radius: str
    blast_scope: str = "service"  # replica, route, service, multi-service or platform


@dataclass(frozen=True)
class Plan:
    id: str
    incident_id: str
    actions: list[ProposedAction]  # ordered least to most invasive
    considered: list[str] = dc_field(default_factory=list)  # ladder levels skipped, with the reason


@dataclass(frozen=True)
class GuardResult:
    guard: str  # name of the guard that decided
    decision: Decision
    reason: str


@dataclass(frozen=True)
class Verdict:
    """Outcome of the whole safety chain for one action."""

    action_id: str
    decision: Decision
    results: list[GuardResult]


# ---------- Verify (R6, R12) ----------

@dataclass(frozen=True)
class Verification:
    cause_removed: bool
    symptom_resolved: bool
    sli_after: float | None
    note: str


# ---------- Incident and history ----------

@dataclass
class Incident:
    id: str
    summary: str
    service: str
    status: Status
    opened_at: datetime
    severity: Severity | None = None
    severity_reason: str = ""
    attribution: Attribution | None = None
    blast_radius: BlastRadius | None = None
    error_budget_consumed: float | None = None
    error_budget_remaining: float | None = None


@dataclass(frozen=True)
class HistoryEvent:
    """One entry in the append-only audit log. Never edited or deleted."""

    id: str
    entity_id: str
    event_type: EventType
    actor: str  # person, role, "platform" or "agent"
    timestamp: datetime
    note: str
    data: dict[str, Any] = dc_field(default_factory=dict)
