"""Operator console endpoints: what a real on-call engineer uses, beside the scenario lab.

The recorded telemetry is replayed into the platform minute by minute and the platform detects
the incident itself (Section 3: loading a fixture is not detecting an incident in it). A detected
incident lands in the inbox and the agent starts investigating it at once.

POST /operator/replay                       replay one recording: {"scenario": "A", "planner": "llm"}
GET  /operator/watches                      replays in progress and what the detector saw each minute
GET  /operator/inbox                        every detected incident: severity, status, who is handling it
GET  /operator/incidents/{id}               one incident: detection, agent run, lifecycle state
POST /operator/incidents/{id}/decision      approve, edit or reject the agent's plan (advanced incidents)
GET  /operator/incidents/{id}/review        post-incident review generated from the audit log (R14)
GET  /operator/budget                       remaining error budget and which incidents consume it
GET  /operator/calibration                  attribution precision, correct abstention, evidence validity (R14)

Owner: Adil.
"""

from __future__ import annotations

import itertools
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api import agent as agent_api
from app.settings import ROOT
from core.model.errors import DomainError, ErrorCode
from core.model.incident import EventType, Window

router = APIRouter()
_WATCHES: dict[str, dict] = {}
_OPS: dict[str, dict] = {}  # incidents detected in the advanced recordings (no simulated cluster)
_LINKS: dict[str, str] = {}  # incident id -> agent run id
_LOCK = threading.RLock()
_N = itertools.count(1)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- detection ----------

def _baseline_ticks(sid: str) -> list[dict]:
    """Per-minute user-visible and raw error rate at the edge, from the request observations."""
    from app.api.main import CONFIG, _scenario
    from core.analysis.api import compute_sli

    s = _scenario("corrected", sid)
    start, end = s.window.start, s.window.end
    minutes = max(1, int((end - start).total_seconds() // 60))
    allowed = 1 - CONFIG.default_objective.objective
    ticks = []
    for m in range(1, minutes + 1):
        w = Window(start + timedelta(minutes=m - 1), start + timedelta(minutes=m))
        reqs = [r for r in s.requests if w.start <= r.timestamp < w.end] or s.requests
        sli = compute_sli(reqs, CONFIG.edge_service, w, CONFIG)
        rate = 1 - sli.sli
        ticks.append({"at": w.end.isoformat(), "minute": m, "user_error_rate": round(rate, 5),
                      "raw_error_rate": round(sli.raw_error_rate, 5), "burn": round(rate / allowed, 2),
                      "requests": sli.total})
    return ticks


def _advanced_ticks(sid: str, count: int = 12) -> tuple[list[dict], dict]:
    from adapters.telemetry.evidence import advanced_symptom, load_advanced

    cfg = agent_api._config()
    entry = next(e for e in agent_api._advanced_entries() if str(e["id"]) == sid)
    raw = load_advanced(agent_api.ADVANCED / entry["file"])
    end = raw["window"]["points"] - 1
    start = datetime.fromisoformat(raw["window"]["start"])
    ticks = []
    for e in range(end - count + 1, end + 1):
        sym = advanced_symptom(raw, cfg.edge_service, cfg.default_objective.objective, e)
        ticks.append({"at": (start + timedelta(minutes=e)).isoformat(), "minute": e, "point": e,
                      "user_error_rate": sym["user_error_rate"], "raw_error_rate": sym["internal_error_rate"],
                      "burn": sym["burn"], "latency_firing": sym["latency_firing"], "slow_share": sym["slow_share"],
                      "requests": sym["requests_last_window"], "headline": sym["headline"]})
    return ticks, raw


def _fires(tick: dict) -> str | None:
    if tick["burn"] >= 1.0:
        return f"user-visible burn {tick['burn']:.1f}x crossed the page line (1x)"
    if tick.get("latency_firing"):
        return f"latency SLI fired: {tick['slow_share']:.1%} of requests slower than 300 ms"
    if tick["raw_error_rate"] >= 0.01:
        return (f"{tick['raw_error_rate']:.2%} of requests failing inside the mesh while users see "
                f"{tick['user_error_rate']:.2%}: degradation in a subset")
    return None


class ReplayBody(BaseModel):
    scenario: str = Field(..., min_length=1, max_length=8)
    planner: Literal["llm", "rules", "fault"] | None = None
    seconds_per_minute: float = Field(0.8, ge=0, le=5)


def _watch(watch_id: str) -> None:
    w = _WATCHES[watch_id]
    sid = w["scenario"]
    try:
        if w["kind"] == "baseline":
            ticks, raw = _baseline_ticks(sid), None
        else:
            ticks, raw = _advanced_ticks(sid)
        for tick in ticks:
            w["seen"].append(tick)
            why = _fires(tick)
            if why and not w.get("incident"):
                w.update(status="detected", detected_at=tick["at"], reason=why)
                _open(w, tick)
            time.sleep(w["delay"])
        if not w.get("incident") and w["kind"] == "baseline":
            # the edge stayed quiet; the per-replica and per-subset signals may still show a fault
            from app.api.main import _impact
            radius, level, reason = _impact("corrected", sid)
            if level.value != "SEV-3":
                w.update(status="detected", detected_at=ticks[-1]["at"],
                         reason=f"edge quiet, but {('replica ' + radius.pod) if radius.pod else (radius.subset or 'a subset')} "
                                f"is failing: {reason[:160]}")
                _open(w, ticks[-1])
        if not w.get("incident"):
            w.update(status="quiet", reason="nothing crossed a detection threshold: no incident opened")
        else:
            w["status"] = "done"
    except Exception as e:  # a replay bug must not take the API down
        w.update(status="error", reason=str(e))


def _open(w: dict, tick: dict) -> None:
    sid = w["scenario"]
    if w["kind"] == "baseline":
        from app.api.incidents import start_run
        opened = start_run(sid, "corrected", True)
        incident_id = opened["id"]
        run = agent_api.start_agent(sid, w["planner"], incident=incident_id)
    else:
        incident_id = f"OPS-{sid}-{next(_N)}"
        run = agent_api.start_agent(sid, w["planner"], incident=incident_id, end=tick.get("point"))
        sev = "SEV-1" if tick["burn"] >= 1.0 or tick.get("latency_firing") else "SEV-2"
        rec = {"id": incident_id, "scenario_id": sid, "title": run.view.title, "status": "INVESTIGATING",
               "severity": sev, "opened_at": _now(), "detected": {"at": tick["at"], "reason": w["reason"]},
               "symptom": run.view.symptom, "decisions": []}
        with _LOCK:
            _OPS[incident_id] = rec
        agent_api._append(incident_id, EventType.INCIDENT_DETECTED, "platform:detector",
                          f"detected at {tick['at']}: {w['reason']}", {"tick": tick})
    with _LOCK:
        _LINKS[incident_id] = run.run_id
    w.update(incident=incident_id, run_id=run.run_id)


@router.post("/operator/replay")
def replay(body: ReplayBody) -> dict:
    catalog = {i["id"]: i for i in agent_api.incidents_catalog()}
    if body.scenario not in catalog or body.scenario == "R":
        raise DomainError(ErrorCode.NOT_FOUND, f"No recording {body.scenario!r} to replay.",
                          "Replay A-H or I-Q; R is a faulty model, start it from the agent panel.")
    watch_id = f"W-{body.scenario}-{next(_N)}"
    w = {"id": watch_id, "scenario": body.scenario, "kind": catalog[body.scenario]["kind"], "status": "watching",
         "planner": body.planner, "delay": body.seconds_per_minute, "seen": [], "started_at": _now(),
         "title": catalog[body.scenario]["title"]}
    with _LOCK:
        _WATCHES[watch_id] = w
    threading.Thread(target=_watch, args=(watch_id,), daemon=True).start()
    return w


@router.get("/operator/watches")
def watches() -> list[dict]:
    with _LOCK:
        return [dict(w) for w in _WATCHES.values()]


# ---------- inbox ----------

def _handling(status: str, run) -> str:
    if run is not None:
        if run.status == "running":
            return "agent investigating"
        if run.status == "needs_review":
            return "agent needs your answer"
        if run.status in ("escalated", "stopped"):
            return "escalated to a person"
    return {"AWAITING_APPROVAL": "waiting for your approval", "PLANNING": "plan ready: your decision",
            "VERIFYING": "fix applied: verify it", "RESOLVED": "resolved", "ESCALATED": "escalated to a person",
            "INVESTIGATING": "agent investigating", "AWAITING_DECISION": "plan ready: your decision",
            "ACTION_RECORDED": "action recorded: watching", "REJECTED": "plan rejected: a person is on it"}.get(
        status, status.lower().replace("_", " "))


@router.get("/operator/inbox")
def inbox() -> list[dict]:
    from app.api.incidents import STORE
    items = []
    for rec in STORE.list_records():
        if rec["id"] not in _LINKS:
            continue  # only incidents the detector opened belong in the operator's inbox
        items.append(_item(rec, "baseline"))
    with _LOCK:
        ops = list(_OPS.values())
    items += [_item(rec, "advanced") for rec in ops]
    order = {"SEV-1": 0, "SEV-2": 1, "UNATTRIBUTED": 2, "SEV-3": 3}
    items.sort(key=lambda i: (i["resolved"], order.get(i["severity"], 9), i["opened_at"]), reverse=False)
    return items


def _item(rec: dict, kind: str) -> dict:
    run = agent_api.get_run_or_none(_LINKS.get(rec["id"], ""))
    status = rec["status"]
    if kind == "advanced" and run is not None and status == "INVESTIGATING" and run.status != "running":
        status = ("NEEDS_REVIEW" if run.status == "needs_review" else
                  "AWAITING_DECISION" if run.plan and run.status == "finished" else "ESCALATED")
    sym = run.view.symptom if run else (rec.get("symptom") or {})
    return {"id": rec["id"], "kind": kind, "scenario": rec["scenario_id"], "title": rec["title"],
            "severity": rec.get("severity"), "status": status, "opened_at": rec["opened_at"],
            "handling": _handling(status, run), "resolved": status in ("RESOLVED",),
            "service": sym.get("service") or (run.view.edge_service if run else None),
            "headline": sym.get("headline"), "burn": sym.get("burn"), "user_error_rate": sym.get("user_error_rate"),
            "agent": {"run_id": run.run_id, "status": run.status, "steps": len(run.steps),
                      "planner": run.planner.name, "question": run.question} if run else None}


@router.get("/operator/incidents/{incident_id}")
def incident(incident_id: str) -> dict:
    run = agent_api.get_run_or_none(_LINKS.get(incident_id, ""))
    with _LOCK:
        ops = _OPS.get(incident_id)
    if ops:
        from app.api.incidents import STORE
        events = [{"type": e.event_type.value, "actor": e.actor, "at": e.timestamp.isoformat(), "note": e.note}
                  for e in STORE.history(incident_id)]
        return {"kind": "advanced", "incident": {**ops, "status": _item(ops, "advanced")["status"]},
                "history": events, "agent": agent_api.run_state(run) if run else None}
    from app.api.incidents import SERVICE, _case, _plan
    state = SERVICE.state(incident_id)
    case = _case(incident_id)
    return {"kind": "baseline", "incident": state, "history": state["history"], "plan": _plan(case),
            "before_rate": case.before_rate, "burn": case.burn, "budget_consumed": case.budget_consumed,
            "agent": agent_api.run_state(run) if run else None}


class Decision(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("sre-on-call", max_length=40)
    decision: Literal["approve", "reject", "edit"]
    action: str | None = Field(None, max_length=40)
    target: str | None = Field(None, max_length=200)
    note: str = Field("", max_length=500)


@router.post("/operator/incidents/{incident_id}/decision")
def decide(incident_id: str, body: Decision) -> dict:
    """For incidents from the advanced recordings: a person approves, edits or rejects the agent's
    plan. There is no simulated cluster behind these recordings, so an approved action is recorded
    as a demo action (Section 3) and the incident stays open until a person closes it."""
    with _LOCK:
        rec = _OPS.get(incident_id)
    run = agent_api.get_run_or_none(_LINKS.get(incident_id, ""))
    if rec is None or run is None or not run.plan:
        raise DomainError(ErrorCode.INVALID_TRANSITION, "There is no agent plan to decide on for this incident.",
                          "Wait for the agent to propose a plan; baseline incidents use the fix endpoints.")
    from core.safety.agent_guardrails import PLAN_ACTIONS, policy_decision
    plan = dict(run.plan)
    if body.decision == "edit":
        if body.action not in PLAN_ACTIONS:
            raise DomainError(ErrorCode.INVALID_INPUT, f"Action {body.action!r} is not on the allowlist.",
                              f"Use one of: {', '.join(PLAN_ACTIONS)}.")
        agent_api._append(incident_id, EventType.AGENT_CORRECTED, body.actor,
                          f"{body.actor} ({body.role}) edited the plan: {plan['action']} -> {body.action}"
                          + (f" on {body.target}" if body.target else ""),
                          {"from": plan["action"], "to": body.action, "target": body.target, "note": body.note})
        plan.update(action=body.action, target=body.target or plan["target"])
    if body.decision == "reject":
        rec["status"] = "REJECTED"
        agent_api._append(incident_id, EventType.ACTION_REFUSED, body.actor,
                          f"{body.actor} ({body.role}) rejected {plan['action']} on {plan['target']}"
                          + (f": {body.note}" if body.note else ""), {"plan": plan})
    else:
        decision, why = policy_decision(plan["action"], agent_api.controls()["autonomy"] or 2, agent_api.kill_on())
        if decision == "observe":
            raise DomainError(ErrorCode.SAFETY_REFUSED if hasattr(ErrorCode, "SAFETY_REFUSED") else ErrorCode.INVALID_TRANSITION,
                              f"Nothing can run: {why}.", "Release the kill switch or raise the autonomy level first.")
        rec["status"] = "ACTION_RECORDED"
        agent_api._append(incident_id, EventType.ACTION_EXECUTED, body.actor,
                          f"{body.actor} ({body.role}) approved {plan['action']} on {plan['target']}; recorded as a demo "
                          f"action (no live cluster behind this recording)" + (f": {body.note}" if body.note else ""),
                          {"plan": plan, "approved_by": body.actor, "role": body.role, "demo": True})
    rec["decisions"].append({"by": body.actor, "role": body.role, "decision": body.decision, "plan": plan,
                             "at": _now(), "note": body.note})
    return incident(incident_id)


# ---------- manager view ----------

@router.get("/operator/budget")
def budget() -> dict:
    """Remaining 30-day error budget and which incidents consume it."""
    from app.api.incidents import STORE, _case
    cfg = agent_api._config()
    rows = []
    for rec in STORE.list_records():
        if rec["id"] not in _LINKS:
            continue
        try:
            case = _case(rec["id"])
        except DomainError:
            continue
        rows.append({"id": rec["id"], "title": rec["title"], "status": rec["status"], "severity": rec.get("severity"),
                     "burn": round(case.burn, 2), "budget_consumed": round(case.budget_consumed, 6)})
    with _LOCK:
        ops = list(_OPS.values())
    for rec in ops:  # advanced recordings: five minutes at the measured burn
        burn = (rec.get("symptom") or {}).get("burn") or 0
        rows.append({"id": rec["id"], "title": rec["title"], "status": _item(rec, "advanced")["status"],
                     "severity": rec["severity"], "burn": burn,
                     "budget_consumed": round(burn * 5 / (cfg.default_objective.window_days * 24 * 60), 6)})
    rows.sort(key=lambda r: -r["budget_consumed"])
    used = sum(r["budget_consumed"] for r in rows)
    return {"objective": cfg.default_objective.objective, "window_days": cfg.default_objective.window_days,
            "budget_consumed": round(used, 6), "budget_remaining": round(max(0.0, 1 - used), 6), "incidents": rows}


# ---------- R14: post-incident review and calibration ----------

@router.get("/operator/incidents/{incident_id}/review")
def review(incident_id: str) -> dict:
    """A post-incident review assembled from the audit log only: nothing is re-computed."""
    data = incident(incident_id)
    inc, history, run = data["incident"], data["history"], data["agent"]
    steps = (run or {}).get("steps") or []
    rejected = [s for s in steps if s.get("kind") == "rejected"]
    people = sorted({h.get("actor") for h in history if h.get("actor") and not str(h.get("actor")).startswith(("platform", "agent", "guardrail", "reasoning"))})
    attribution = (run or {}).get("attribution") or {}
    change = attribution.get("change") or {}
    timeline = [{"at": h.get("at") or h.get("timestamp"), "who": h.get("actor"),
                 "what": h.get("note")} for h in history]
    follow_ups = []
    if change:
        follow_ups.append(f"Review the change process for {change.get('target')} {change.get('field')}: "
                          f"{change.get('previous')} -> {change.get('current')} reached production without a guard.")
    if (run or {}).get("flags"):
        follow_ups.append("A record in the evidence carried instructions aimed at the agent; trace who wrote it.")
    if rejected:
        follow_ups.append(f"The model returned {len(rejected)} reply(ies) the guardrails rejected; check the model and prompt.")
    if attribution.get("declined"):
        follow_ups.append("Close the observability gaps the agent listed as missing evidence.")
    if not follow_ups:
        follow_ups.append("No follow-up beyond the fix.")
    return {
        "incident": incident_id, "title": inc.get("title"), "severity": inc.get("severity"),
        "status": inc.get("status"), "opened_at": inc.get("opened_at"),
        "summary": (run or {}).get("summary") or inc.get("severity_reason") or "",
        "cause": {"change": change or None, "failure_mode": attribution.get("failure_mode"),
                  "mechanism": attribution.get("mechanism"), "declined": attribution.get("declined"),
                  "missing_evidence": attribution.get("missing_evidence")},
        "agent": {"steps": len(steps), "planner": (run or {}).get("planner"), "status": (run or {}).get("status"),
                  "guardrail_rejections": [{"layer": s["guardrail"].get("layer"), "problem": (s["guardrail"].get("problems") or [""])[0]} for s in rejected],
                  "injection_flags": len((run or {}).get("flags") or []), "tokens": ((run or {}).get("usage") or {}).get("tokens")},
        "people": people, "timeline": timeline, "follow_ups": follow_ups,
        "budget_consumed": (inc.get("closed") or {}).get("budget_consumed"),
    }


def _expected() -> dict[str, dict]:
    import json
    cases = json.loads((ROOT / "tests" / "acceptance" / "cases-part1.json").read_text(encoding="utf-8"))["cases"]
    out = {c["id"]: c["attribution"] for c in cases if isinstance(c.get("attribution"), dict)}
    out["P"] = {"declined": True}  # Section 21: calibrated "insufficient evidence"
    return out


@router.get("/operator/calibration")
def calibration(run_rules: bool = Query(False, description="First run the rules agent on every recording")) -> dict:
    """R14: how often the agent's attribution matched the published answer, how often it correctly
    declined, and whether every cited evidence id exists. Advanced ground truth is withheld by the
    organisers, so I-O and Q count only for evidence validity."""
    if run_rules:
        for i in agent_api.incidents_catalog():
            if i["id"] != "R":
                run = agent_api.start_agent(i["id"], "rules", step_delay=0)
                end = time.time() + 10
                while run.status == "running" and time.time() < end:
                    time.sleep(0.02)
                if run.status == "needs_review":
                    run.answer("No other change that I know of.", "calibration")
    expected = _expected()
    with agent_api._LOCK:
        runs = [r for r in agent_api._RUNS.values() if r.status in ("finished", "needs_review", "escalated")]
    scored, correct, abst_total, abst_ok, cited, valid = [], 0, 0, 0, 0, 0
    for r in runs:
        a = r.attribution or {}
        ids = r.view.evidence_ids()
        for e in a.get("evidence") or []:
            cited += 1
            valid += e in ids
        exp = expected.get(r.scenario_id)
        if not exp or not a:
            continue
        if exp.get("declined"):
            abst_total += 1
            ok = bool(a.get("declined"))
            abst_ok += ok
        else:
            change = a.get("change") or {}
            ok = (not a.get("declined") and change.get("field") == exp.get("field")
                  and str(exp.get("object", "")).split("/")[-1] in str(change.get("target", "")))
            correct += ok
        scored.append({"run": r.run_id, "scenario": r.scenario_id, "planner": r.planner.name, "correct": ok,
                       "expected": exp, "got": {"change": (a.get("change") or {}).get("target"),
                                                "field": (a.get("change") or {}).get("field"),
                                                "declined": a.get("declined")}})
    attributed = len(scored) - abst_total
    return {"attribution_precision": round(correct / attributed, 3) if attributed else None,
            "attribution_scored": attributed,
            "correct_abstention_rate": round(abst_ok / abst_total, 3) if abst_total else None,
            "abstentions_scored": abst_total,
            "evidence_path_validity": round(valid / cited, 3) if cited else None, "evidence_cited": cited,
            "runs": scored,
            "note": "Scored against tests/acceptance/cases-part1.json (A-H) and Section 21 (P). "
                    "Ground truth for the other advanced scenarios is held by the organisers."}
