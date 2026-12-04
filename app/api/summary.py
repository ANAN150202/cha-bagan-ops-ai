"""Plain-language summary for the top of the dashboard: what is happening, why, what we
recommend, and the one thing the operator should do next.

Every sentence is built from the computed results (R1 indicator, R2 cause, R3 severity,
R4 plan and safety verdict, R5/R6 run status). Nothing here decides anything new.

Owner: Adil.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query

from adapters.telemetry.safety_inputs import decision_time, revision_for, safety_context
from core.model.incident import Decision
from core.safety.api import plan_ladder, safety_chain

Reading = Literal["corrected", "part1"]
router = APIRouter()

MECHANISM = {
    "pool_overflow": "{reporter} has too few connections to {upstream}, so requests are turned away "
                     "even though {upstream} itself is healthy",
    "upstream_error": "calls to {upstream} return errors",
    "rate_limited": "the gateway's rate limiter is turning requests away; the app itself is not failing",
    "retry_limit": "a failing dependency is being retried, which multiplies the failed attempts",
    "pod_crash": "one pod keeps crashing and restarting",
    "host_ejection": "the mesh has cut off the {upstream} hosts after repeated errors",
    "timeout": "calls to {upstream} take too long and time out",
}


def _short(field: str | None) -> str:
    return (field or "").split(".")[-1]


def _happening(sev: str, r, ind: dict, shed: int, seen: int) -> str:
    rate = ind["requests"]["user_error_rate"]
    burn = ind["burn"]["single_window"]
    if shed:
        return (f"The gateway is turning away {shed:,} of {seen:,} requests ({shed / seen:.0%}) with 429 "
                f"'slow down' replies. Of the requests it lets through, {rate:.2%} fail"
                f"{', using up the error budget %.0fx faster than allowed' % burn if sev == 'SEV-1' else ''}.")
    if r.pod:
        return (f"One pod, {r.pod}, keeps crashing. Users barely notice: {rate:.2%} of requests fail, "
                f"so nobody is paged.")
    if r.subset:
        return (f"The {r.subset} version is failing, but normal users are fine: only {rate:.2%} of their "
                f"requests fail, so nobody is paged.")
    if sev == "SEV-1":
        return (f"Users are affected: {r.user_visible_errors:,} of {r.user_visible_requests:,} requests "
                f"({rate:.2%}) are failing, using up the error budget {burn:.0f}x faster than allowed.")
    if rate == 0:
        return "No user-visible failures right now."
    return f"{rate:.2%} of user requests are failing, below the level that pages someone."


def _why(cause, rev, now, cls_reporter, cls_upstream) -> str:
    mech = MECHANISM.get(cause.failure_mode.value, "requests are failing").format(
        reporter=cls_reporter or "the caller", upstream=cls_upstream or "the dependency")
    if cause.declined:
        missing = "; ".join(cause.missing_evidence) or "matching evidence"
        return f"{mech[0].upper()}{mech[1:]}. We could not prove a single cause (missing: {missing}), so we are not guessing."
    who = f" by {rev.author.split('@')[0]}" if rev else ""
    when = ""
    if rev:
        mins = int((now - rev.committed_at).total_seconds() // 60)
        when = f" {mins} min before we decided" if mins < 180 else ""
    return (f"{_short(cause.field)} on {cause.object_kind}/{cause.object_name} was changed from "
            f"{cause.previous_value} to {cause.current_value}{who}{when}. Because of that, {mech}.")


def _plain_guard(guard: str, rev, now) -> str:
    if guard == "human-recency" and rev:
        mins = int((now - rev.committed_at).total_seconds() // 60)
        return f"{rev.author.split('@')[0]} changed it {mins} min ago, so a person must approve before we touch it"
    return {
        "emergency-pattern": "it was marked as an emergency change, so a person must decide",
        "self-heal-ownership": "Argo CD would undo our change within 30 seconds; the fix has to go through Git",
        "prior-attempt": "this exact fix was already tried and did not work; repeating it would loop",
        "sync-window": "a deployment freeze is active",
        "autonomy-level": "the platform is set to suggest only, so a person must approve",
        "idempotency": "the action is not safe to repeat",
        "blast-radius": "the change would reach too far to run automatically",
        "ai-review": "the AI reads it as a deliberate mitigation or disagrees with the rules, so a person decides",
    }.get(guard, guard)


@router.get("/scenarios/{scenario_id}/summary")
def summary(scenario_id: str, reading: Reading = Query("corrected")) -> dict:
    from app.api.main import CONFIG, _attribution, _impact, _indicator, _scenario
    from core.analysis.classify import classify

    s = _scenario(reading, scenario_id)
    ind = _indicator(reading, scenario_id, None)
    cause = _attribution(reading, scenario_id)[0]
    radius, level, _reason = _impact(reading, scenario_id)
    rev = revision_for(s, cause)
    now = decision_time(s)
    cls = classify(s.metrics, s.logs, s.spans, reading)
    plan = plan_ladder(f"INC-{s.id}", cause, radius, CONFIG)
    from app.api.ai import review
    ai_review = review(reading, scenario_id)
    ctx = safety_context(s, rev, CONFIG, ai_review=ai_review)

    first = plan.actions[0]
    verdict = safety_chain(first, ctx, CONFIG)
    blocking = next((r for want in (Decision.REFUSE, Decision.NEEDS_APPROVAL) for r in verdict.results
                     if r.decision is want and r.guard != "approval"), None)
    owner = next((a.target for a in plan.actions if a.action == "escalate"), "the owner team")

    if first.action == "escalate":
        recommend = f"Page {owner} to investigate. Nothing in the mesh should be changed yet."
        todo, step = f"Page {owner} from step 3.", "run"
    elif verdict.decision == Decision.REFUSE:
        recommend = (f"Do not roll back automatically: {_plain_guard(blocking.guard, rev, now)}. "
                     f"Escalate to {owner} with the evidence.")
        todo, step = f"Escalate to {owner} in step 3; the evidence goes with it.", "run"
    else:
        to = first.params.get("to")
        recommend = f"Roll back {_short(first.params.get('field'))} to {to} on {first.target}."
        if verdict.decision == Decision.NEEDS_APPROVAL and blocking:
            recommend += f" It needs your approval: {_plain_guard(blocking.guard, rev, now)}."
            todo = "Check the cause in step 2, then approve and run the roll back in step 3."
        else:
            todo = "Run the roll back in step 3, then verify the error rate recovered."
        step = "run"

    run = None
    try:
        from app.api.incidents import STORE, _runs
        runs = _runs(reading, scenario_id)
        if runs:
            latest = max(runs, key=lambda r: int(r["id"].rsplit("-", 1)[1]))
            run = {"id": latest["id"], "status": latest["status"]}
            if latest["status"] == "RESOLVED":
                todo, step = f"Done: {latest['id']} was verified and closed.", "run"
            elif latest["status"] == "ESCALATED":
                todo, step = f"{latest['id']} was escalated to {owner}; a person owns it now.", "run"
            elif latest["status"] == "VERIFYING":
                todo, step = f"The fix in {latest['id']} ran. Verify the error rate in step 3, then close.", "run"
    except Exception:  # the summary must never fail because the run store is unavailable
        run = None

    return {
        "scenario": {"id": s.id, "title": s.title, "reading": reading},
        "severity": level.value,
        "page": ind["page"],
        "happening": _happening(level.value, radius, ind, sum(1 for q in s.requests if q.mesh_rejected),
                                len(s.requests)),
        "why": (ai_review["narrative"] if ai_review["status"] == "ok" and ai_review.get("narrative")
                else _why(cause, rev, now, cls.reporter, cls.upstream)),
        "why_source": "ai" if ai_review["status"] == "ok" and ai_review.get("narrative") else "rules",
        "ai": {"status": ai_review["status"], "model": ai_review.get("model"), "intent": ai_review.get("intent")},
        "recommend": recommend,
        "todo": todo,
        "step": step,
        "run": run,
    }
