"""R4: recovery ladder plan, least to most invasive; every action has idempotency class,
reversibility and blast radius.

The plan walks the ladder from the gentlest level up. A level that does not fit the
attributed cause is skipped with the reason, so the operator sees what was considered.
There is no "restart the service" action at all, and escalation is always the last step.

Owner: Shihab.
"""

from __future__ import annotations

from core.model.config import PlatformConfig
from core.model.incident import (Attribution, BlastRadius, FailureMode, IdempotencyClass,
                                 LadderLevel, Plan, ProposedAction)

# Narrowest to widest. The blast-radius guard compares against config auto_max_blast_scope.
BLAST_SCOPES = ("none", "replica", "route", "service", "multi-service", "platform")


def build_plan(incident_id: str, attribution: Attribution, radius: BlastRadius | None,
               config: PlatformConfig) -> Plan:
    plan_id = f"PLAN-{incident_id}"
    target = (f"{attribution.object_kind}/{attribution.object_name}"
              if attribution.object_kind and attribution.object_name else None)
    owner = _owner(attribution, config)

    if attribution.declined or not target or attribution.field is None:
        return Plan(
            id=plan_id, incident_id=incident_id,
            actions=[_escalate(plan_id, owner, "no attributed change, so a human reviews the evidence")],
            considered=["roll back: skipped, there is no attributed change to roll back"],
        )

    considered = [
        f"retry with backoff: skipped, {_why_not_retry(attribution.failure_mode)}",
        "refresh: skipped, refreshing endpoints or connections does not change the configured value",
        f"circuit-break: skipped, {_why_not_circuit_break(attribution.failure_mode)}",
        f"fall back: skipped, no fallback route is configured for {attribution.object_name}",
    ]
    actions = [_roll_back(plan_id, target, attribution, radius)]
    considered.append("quarantine: skipped, no single replica is at fault")
    actions.append(_escalate(plan_id, owner, "if the rollback is held, refused or does not restore the indicator"))
    return Plan(id=plan_id, incident_id=incident_id, actions=actions, considered=considered)


def _roll_back(plan_id: str, target: str, a: Attribution, radius: BlastRadius | None) -> ProposedAction:
    impact = ""
    if radius is not None:
        impact = (f"; {radius.user_visible_requests:,} user-visible requests at "
                  f"{radius.user_visible_error_rate:.2%} errors across {', '.join(radius.services)}")
    return ProposedAction(
        id=f"{plan_id}-roll-back",
        ladder_level=LadderLevel.ROLL_BACK,
        action="roll_back",
        target=target,
        params={
            "field": a.field,
            "from": a.current_value,
            "to": a.previous_value,
            "change_event": a.change_event,
            "channel": "cluster",  # applied to the running mesh, not committed to Git
            "idempotency_key": f"roll_back:{target}:{a.field}:{a.previous_value}",
        },
        idempotency_class=IdempotencyClass.IDEMPOTENT,
        reversible=True,
        reversibility_note=(f"setting {a.field} back to {a.previous_value} is undone by re-applying "
                            f"{a.current_value}; replaying it sets the same value again"),
        blast_radius=f"one upstream route: callers of {a.object_name} through {target}{impact}",
        blast_scope="route",
    )


def _escalate(plan_id: str, owner: str, when: str) -> ProposedAction:
    return ProposedAction(
        id=f"{plan_id}-escalate",
        ladder_level=LadderLevel.ESCALATE,
        action="escalate",
        target=owner,
        params={"when": when, "idempotency_key": f"escalate:{plan_id}:{owner}"},
        idempotency_class=IdempotencyClass.IDEMPOTENT,
        reversible=True,
        reversibility_note="a page changes no system state; it is acknowledged and closed by a human",
        blast_radius="none: notifies people, changes nothing in the mesh",
        blast_scope="none",
    )


def _owner(a: Attribution, config: PlatformConfig) -> str:
    info = config.service(a.object_name) if a.object_name else None
    return info.owner if info else "on-call SRE"


def _why_not_retry(mode: FailureMode) -> str:
    return {
        FailureMode.POOL_OVERFLOW: "retries add load to a connection pool that is already full",
        FailureMode.RATE_LIMITED: "retrying shed requests works against the rate limiter",
        FailureMode.RETRY_LIMIT: "the mesh already exhausted its retries",
    }.get(mode, "the cause is a configuration change, and retries do not remove it")


def _why_not_circuit_break(mode: FailureMode) -> str:
    if mode is FailureMode.POOL_OVERFLOW:
        return "the connection-pool limit already acts as a breaker; tightening it fails more requests"
    return "no single failing route to isolate without also cutting healthy traffic"
