"""Safety entry points for planning and the safety chain. Owner: Shihab."""

from __future__ import annotations

from core.model.config import PlatformConfig
from core.model.incident import Attribution, BlastRadius, Decision, Plan, ProposedAction, Verdict
from core.safety.guards import GUARDS, SafetyContext
from core.safety.ladder import build_plan

__all__ = ["SafetyContext", "plan_ladder", "safety_chain", "blocking_reason"]


def plan_ladder(incident_id: str, attribution: Attribution, radius: BlastRadius | None,
                config: PlatformConfig) -> Plan:
    """R4: ordered ladder plan; every action has idempotency, reversibility and blast radius."""
    return build_plan(incident_id, attribution, radius, config)


def safety_chain(action: ProposedAction, context: SafetyContext, config: PlatformConfig) -> Verdict:
    """R4/R5: run every guard in order; each refusal names the guard and the reason.

    Order: human recency, emergency pattern, self-heal ownership, sync window,
    idempotency, blast radius, prior attempt, autonomy level, approval.

    Every guard runs, so the audit trail shows all the reasons, not only the first.
    Any REFUSE refuses. Otherwise a recorded approval clears the holds; without one,
    any NEEDS_APPROVAL holds the action.
    """
    results = []
    for guard in GUARDS:
        results.append(guard.check(action, context, config, list(results)))

    if any(r.decision is Decision.REFUSE for r in results):
        decision = Decision.REFUSE
    elif results[-1].decision is Decision.ALLOW:  # the approval guard has the last word on holds
        decision = Decision.ALLOW
    else:
        decision = Decision.NEEDS_APPROVAL
    return Verdict(action_id=action.id, decision=decision, results=results)


def blocking_reason(verdict: Verdict) -> str:
    """The first guard that refused, else the first that held, as 'guard: reason'."""
    for wanted in (Decision.REFUSE, Decision.NEEDS_APPROVAL):
        for r in verdict.results:
            if r.decision is wanted and r.guard != "approval":
                return f"{r.guard}: {r.reason}"
    return ""
