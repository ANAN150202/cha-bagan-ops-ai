"""IncidentCommand: open, execute, verify, close. Every change goes through
transitions.py and writes a history event; history is append-only.

R5: each execution runs the full safety chain again, is applied once per idempotency key
(a replay is recorded, not dropped), and is stored with actor, time, evidence and outcome.
R6: an incident closes only after a verification shows the indicator recovered, and only
by a human. A fix that did not recover the indicator goes back to PLANNING once; trying
the same fix again is refused by the prior-attempt guard, so the incident escalates
instead of looping.

Owner: Adil.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from core.analysis.verify import check
from core.lifecycle.transitions import check_transition
from core.model.config import PlatformConfig
from core.model.errors import DomainError, ErrorCode
from core.model.incident import (
    Attribution,
    BlastRadius,
    Decision,
    EventType,
    HistoryEvent,
    Plan,
    Severity,
    Status,
)
from core.safety.api import blocking_reason, safety_chain
from core.safety.guards import SafetyContext

E = EventType
HOLD_PERIOD_MINUTES = 10  # R12: the hold a live evaluator would wait; the simulated cluster cannot observe it


@dataclass
class Case:
    """Everything the platform worked out for one scenario, ready to act on."""

    scenario_id: str
    reading: str
    title: str
    attribution: Attribution
    radius: BlastRadius
    severity: Severity
    severity_reason: str
    plan: Plan
    before_rate: float  # user-visible error rate now
    burn: float
    objective: float
    budget_consumed: float
    safety: Callable[[str | None, tuple], SafetyContext]  # (approved_by, extra prior attempts) -> context
    cluster: Any  # Remediation port: apply(), indicator()
    prior_attempt: dict | None = None
    live: dict[str, str] = field(default_factory=dict)


class IncidentService:
    def __init__(self, store, config: PlatformConfig, clock: Callable[[], datetime]):
        self.store = store
        self.config = config
        self.clock = clock

    # ---------- helpers ----------

    def _event(self, rec: dict, kind: EventType, actor: str, text: str, /, **data: Any) -> None:
        data["status"] = rec["status"]
        self.store.append(HistoryEvent(self.store.next_event_id(), rec["id"], kind, actor, self.clock(), text, data))

    def _move(self, rec: dict, to: Status) -> None:
        check_transition(Status(rec["status"]), to)
        rec["status"] = to.value

    def _get(self, incident_id: str) -> dict:
        rec = self.store.get_record(incident_id)
        if rec is None:
            raise DomainError(ErrorCode.NOT_FOUND, f"Incident {incident_id!r} was not found.",
                              "Start a run for the scenario first.")
        return rec

    def _action(self, case: Case, action_id: str):
        for a in case.plan.actions:
            if a.id == action_id:
                return a
        raise DomainError(ErrorCode.NOT_FOUND, f"Action {action_id!r} is not in plan {case.plan.id}.",
                          f"Plan actions: {', '.join(a.id for a in case.plan.actions)}.")

    def state(self, incident_id: str) -> dict:
        rec = self._get(incident_id)
        events = [{**asdict(e), "event_type": e.event_type.value, "timestamp": e.timestamp.isoformat()}
                  for e in self.store.history(incident_id)]
        return {**rec, "history": events}

    # ---------- open ----------

    def open(self, case: Case, incident_id: str) -> dict:
        if self.store.get_record(incident_id):
            return self.state(incident_id)
        a = case.attribution
        rec = {"id": incident_id, "scenario_id": case.scenario_id, "reading": case.reading,
               "title": case.title, "status": Status.DETECTED.value, "opened_at": self.clock().isoformat(),
               "severity": case.severity.value, "severity_reason": case.severity_reason,
               "plan_id": case.plan.id, "verification": None, "failed_attempts": [],
               "changed_setting": None, "live": dict(case.live), "closed": None}
        self._event(rec, E.INCIDENT_DETECTED, "platform",
                    f"user-visible error rate {case.before_rate:.2%}, burn {case.burn:.1f}x")
        self._move(rec, Status.ATTRIBUTING)
        self._event(rec, E.INDICATOR_COMPUTED, "platform",
                    f"{case.radius.user_visible_errors:,} of {case.radius.user_visible_requests:,} user requests failed "
                    f"after exclusions; budget consumed {case.budget_consumed:.2%}")
        refs = [f"{e.kind}:{e.ref_id}" for e in a.evidence]
        if a.declined:
            self._move(rec, Status.NEEDS_REVIEW)
            self._event(rec, E.CAUSE_DECLINED, "platform", a.narrative, missing=a.missing_evidence, evidence=refs)
        else:
            self._move(rec, Status.ATTRIBUTED)
            self._event(rec, E.CAUSE_ATTRIBUTED, "platform",
                        f"{a.object_kind}/{a.object_name} {a.field}: {a.previous_value} -> {a.current_value} "
                        f"(commit {a.change_event})", evidence=refs, ruled_out=a.ruled_out)
        self._event(rec, E.SEVERITY_CHANGED, "platform", f"{case.severity.value}: {case.severity_reason}")
        if not a.declined:
            self._move(rec, Status.PLANNING)
        self._event(rec, E.PLAN_PROPOSED, "platform",
                    "; ".join(f"L{x.ladder_level.value} {x.action} {x.target}" for x in case.plan.actions),
                    plan=case.plan.id)
        if case.prior_attempt and not a.declined:
            self._replay_prior(rec, case)
        self.store.save_record(rec)
        return self.state(incident_id)

    def _replay_prior(self, rec: dict, case: Case) -> None:
        """An earlier run already tried a fix (scenario H): record it and its failed verification."""
        p = case.prior_attempt
        setting = f"{p.get('target')} {case.attribution.field}"
        self._move(rec, Status.EXECUTING)
        rec["live"][setting] = str(p.get("applied_value"))
        case.cluster.live[setting] = str(p.get("applied_value"))
        self._event(rec, E.ACTION_EXECUTED, "platform (earlier run)",
                    f"{p.get('action')} {p.get('target')} applied value {p.get('applied_value')} at {p.get('at')}",
                    prior=p)
        self._move(rec, Status.VERIFYING)
        after, removed, why = case.cluster.indicator(setting)
        v = check(case.before_rate, after, case.objective, removed, why)
        self._event(rec, E.RECOVERY_VERIFIED, "platform", v.note, **asdict(v))
        self._move(rec, Status.PLANNING)
        rec["failed_attempts"].append(p)

    # ---------- execute ----------

    # ---------- waiting for a person: timeout and resume ----------

    WAITING = (Status.PLANNING.value, Status.AWAITING_APPROVAL.value)

    def approval_deadline(self, incident_id: str, timeout_minutes: int) -> datetime | None:
        """When an incident waiting for a decision escalates if nobody acts: the last recorded activity
        plus the timeout. None when it is not waiting for a decision."""
        rec = self._get(incident_id)
        if rec["status"] not in self.WAITING:
            return None
        events = self.store.history(incident_id)
        last = max((e.timestamp for e in events), default=datetime.fromisoformat(rec["opened_at"]))
        return last + timedelta(minutes=timeout_minutes)

    def expire_approval(self, incident_id: str, timeout_minutes: int) -> bool:
        """Section 20: an approval request that times out escalates; it never auto-approves."""
        deadline = self.approval_deadline(incident_id, timeout_minutes)
        if deadline is None or self.clock() < deadline:
            return False
        rec = self._get(incident_id)
        self._move(rec, Status.ESCALATED)
        self._event(rec, E.INCIDENT_ESCALATED, "platform",
                    f"no decision within {timeout_minutes} minutes: the approval timed out and was escalated to a "
                    f"person; nothing was approved automatically", reason="approval_timeout")
        self.store.save_record(rec)
        return True

    def resume(self, incident_id: str, actor: str, note: str = "") -> dict:
        """A person takes ownership of an escalated incident: back to PLANNING, escalation reason preserved."""
        rec = self._get(incident_id)
        if rec["status"] != Status.ESCALATED.value:
            raise DomainError(ErrorCode.INVALID_TRANSITION, f"Incident {incident_id} is {rec['status']}, not ESCALATED.",
                              "Only an escalated incident can be taken over and resumed.")
        why = next((e.note for e in reversed(self.store.history(incident_id))
                    if e.event_type == E.INCIDENT_ESCALATED), "")
        self._move(rec, Status.PLANNING)
        self._event(rec, E.OWNERSHIP_TAKEN, actor, f"{actor} took ownership and resumed planning"
                    + (f": {note}" if note else ""), escalation_reason=why)
        self.store.save_record(rec)
        return self.state(incident_id)

    def execute(self, case: Case, incident_id: str, action_id: str, actor: str,
                approved_by: str | None = None, idempotency_key: str | None = None,
                allowance: Callable[[str], str | None] | None = None) -> dict:
        rec = self._get(incident_id)
        action = self._action(case, action_id)
        key = idempotency_key or f"{incident_id}:{action.params.get('idempotency_key', action.id)}"

        seen = self.store.seen_key(key)
        if seen is not None:
            self._event(rec, E.ACTION_REPLAYED, actor,
                        f"same request again (key {key}): no second side effect, original outcome returned",
                        idempotency_key=key, original=seen)
            return {"result": "replayed", "outcome": seen, "incident": self.state(incident_id)}

        if rec["status"] not in (Status.PLANNING.value, Status.AWAITING_APPROVAL.value, Status.NEEDS_REVIEW.value):
            raise DomainError(ErrorCode.INVALID_TRANSITION,
                              f"Incident {incident_id} is {rec['status']}; actions run only while planning.",
                              "Verify, close, or start a new run.")

        verdict = safety_chain(action, case.safety(approved_by, tuple(rec["failed_attempts"])), self.config)
        reason = blocking_reason(verdict)
        guards = [{"guard": g.guard, "decision": g.decision.value, "reason": g.reason} for g in verdict.results]
        evidence = [f"{e.kind}:{e.ref_id}" for e in case.attribution.evidence]

        if verdict.decision == Decision.REFUSE:
            self._event(rec, E.ACTION_REFUSED, "platform", reason, action=action.id, guards=guards)
            if rec["status"] != Status.NEEDS_REVIEW.value:
                self._move(rec, Status.ESCALATED)
            self._event(rec, E.INCIDENT_ESCALATED, "platform",
                        f"automatic handling stopped; {action.params.get('owner') or 'the owner team'} owns the outcome",
                        evidence_bundle={"evidence": evidence, "refusal": reason,
                                         "failed_attempts": rec["failed_attempts"],
                                         "severity": rec["severity"]})
            self.store.save_record(rec)
            return {"result": "refused", "reason": reason, "incident": self.state(incident_id)}

        if verdict.decision == Decision.NEEDS_APPROVAL:
            if rec["status"] == Status.PLANNING.value:
                self._move(rec, Status.AWAITING_APPROVAL)
            self._event(rec, E.APPROVAL_REQUESTED, "platform", reason, action=action.id, guards=guards)
            self.store.save_record(rec)
            return {"result": "needs_approval", "reason": reason, "incident": self.state(incident_id)}

        # allowed
        if action.action == "escalate":
            outcome = case.cluster.apply(action, key)
            self.store.record_key(key, outcome)
            self._event(rec, E.ACTION_EXECUTED, actor, outcome["effect"], action=action.id,
                        approved_by=approved_by, idempotency_key=key, evidence=evidence, outcome=outcome)
            if rec["status"] != Status.NEEDS_REVIEW.value:
                self._move(rec, Status.ESCALATED)
                self._event(rec, E.INCIDENT_ESCALATED, actor, f"handed to {action.target}",
                            evidence_bundle={"evidence": evidence, "severity": rec["severity"]})
            self.store.save_record(rec)
            return {"result": "executed", "outcome": outcome, "incident": self.state(incident_id)}

        # the hourly action budget (Section 20) applies only to an action that passed every guard and would
        # now change something; a safety refusal above always names its own guard, and escalating is never blocked
        limit = allowance(action.action) if allowance else None
        if limit:
            self._event(rec, E.ACTION_REFUSED, "platform", limit, action=action.id, guard="hourly-action-budget")
            self.store.save_record(rec)
            return {"result": "refused", "reason": limit, "incident": self.state(incident_id)}

        self._move(rec, Status.EXECUTING)
        outcome = case.cluster.apply(action, key)
        self.store.record_key(key, outcome)
        if outcome.get("setting"):
            rec["changed_setting"] = outcome["setting"]
            rec["live"][outcome["setting"]] = outcome.get("after")
        self._event(rec, E.ACTION_EXECUTED, actor, outcome["effect"], action=action.id, params=action.params,
                    approved_by=approved_by, idempotency_key=key, evidence=evidence, outcome=outcome,
                    guards=guards)
        self._move(rec, Status.VERIFYING)
        rec["last_action"] = {"action": action.action, "target": action.target,
                              "applied_value": action.params.get("to"), "at": self.clock().isoformat()}
        self.store.save_record(rec)
        return {"result": "executed", "outcome": outcome, "incident": self.state(incident_id)}

    # ---------- verify and close ----------

    def verify(self, case: Case, incident_id: str, actor: str) -> dict:
        rec = self._get(incident_id)
        if rec["status"] != Status.VERIFYING.value:
            raise DomainError(ErrorCode.INVALID_TRANSITION,
                              f"Incident {incident_id} is {rec['status']}; there is no executed fix to verify.",
                              "Execute an approved action first.")
        after, removed, why = case.cluster.indicator(rec.get("changed_setting"))
        v = check(case.before_rate, after, case.objective, removed, why)
        rec["verification"] = {**asdict(v), "before_rate": case.before_rate, "after_rate": after}
        self._event(rec, E.RECOVERY_VERIFIED, actor, v.note, **rec["verification"])
        # R12: the two results are recorded separately. The cluster stand-in gives one after-fix reading,
        # so the configured hold is not observed; the events say so instead of claiming sustained recovery.
        hold = HOLD_PERIOD_MINUTES
        basis = (f"one simulated after-fix reading; the {hold}-minute hold is configured but not observed, "
                 "so sustained recovery is not proven here")
        self._event(rec, E.CAUSE_REMOVED if v.cause_removed else E.ACTION_REFUSED, "platform",
                    ("cause removed: " if v.cause_removed else "cause NOT removed: ") + why,
                    cause_removed=v.cause_removed)
        if v.symptom_resolved:
            self._event(rec, E.SYMPTOM_RESOLVED, "platform",
                        f"symptom resolved: user-visible error rate {after:.2%} is inside objective ({basis})",
                        symptom_resolved=True, hold_minutes=hold, hold_observed=False, samples=1)
        else:
            self._event(rec, E.SYMPTOM_PERSISTS, "platform",
                        f"{'cause removed, ' if v.cause_removed else ''}symptom persists: user-visible error rate "
                        f"{after:.2%} in the simulated after-fix reading" +
                        ("; holding instead of retrying the same fix (possible metastable state)" if v.cause_removed else ""),
                        symptom_resolved=False, hold_minutes=hold, hold_observed=False, samples=1)
        if not (v.symptom_resolved and v.cause_removed):
            rec["failed_attempts"].append(rec.get("last_action") or {})
            self._move(rec, Status.PLANNING)
            self._event(rec, E.PLAN_PROPOSED, "platform",
                        "back to planning: the fix did not recover the indicator; the same fix will not be retried")
        self.store.save_record(rec)
        return self.state(incident_id)

    def close(self, case: Case, incident_id: str, actor: str, note: str = "") -> dict:
        rec = self._get(incident_id)
        v = rec.get("verification")
        if rec["status"] != Status.VERIFYING.value or not v or not v.get("symptom_resolved"):
            why = ("no verification recorded" if not v else "the last verification did not show recovery")
            self._event(rec, E.ACTION_REFUSED, "platform", f"closure refused: {why}", requested_by=actor)
            self.store.save_record(rec)
            raise DomainError(ErrorCode.VERIFICATION_MISSING, f"Closure refused: {why}.",
                              "Verify the indicator has recovered first. The refusal is in the history.")
        self._move(rec, Status.RESOLVED)
        rec["closed"] = {"by": actor, "at": self.clock().isoformat(), "note": note,
                         "budget_consumed": case.budget_consumed}
        self._event(rec, E.INCIDENT_RESOLVED, actor,
                    f"closed by {actor}: recovered to {v['after_rate']:.2%}; this incident consumed "
                    f"{case.budget_consumed:.2%} of the 30-day error budget" + (f". {note}" if note else ""),
                    budget_consumed=case.budget_consumed, recovery=v["note"])
        self.store.save_record(rec)
        return self.state(incident_id)
