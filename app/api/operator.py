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
POST /platform/reset                        archive the audit log and start clean (nothing is deleted)

Owner: Adil.
"""

from __future__ import annotations

import itertools
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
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


# ---------- surviving a restart: what the detector opened is saved, and rebuilt on first use ----------

_RESTORED = False
_KEEP_TICKS = 600  # enough for the detector chart; older minutes stay in the audit log


def _store():
    from app.api.incidents import STORE
    return STORE


def _save_link(w: dict) -> None:
    """Remember which incident the detector opened from which replay and which agent run handles it."""
    if not w.get("incident"):
        return
    run = agent_api.get_run_or_none(w.get("run_id", ""))
    doc = {k: w.get(k) for k in ("id", "scenario", "kind", "status", "planner", "title", "started_at",
                                 "incident", "run_id", "reason", "detected_at")}
    doc["seen"] = list(w.get("seen") or [])[-_KEEP_TICKS:]
    doc["end"] = w.get("end")
    doc["run"] = {"planner": getattr(run, "planner_name", None) or w.get("planner") or "rules",
                  "started_at": getattr(run, "started_at", None)}
    _store().save_console(w["incident"], "link", doc)


def _save_ops(rec: dict) -> None:
    _store().save_console(rec["id"], "ops", rec)


_LAST_SWEEP = 0.0


def _timeout_minutes() -> int:
    return agent_api._config().safety.approval_timeout_minutes


def _advanced_deadline(rec: dict) -> datetime | None:
    """An advanced incident waits for a person once the agent has a plan and nobody has decided."""
    run = agent_api.get_run_or_none(_LINKS.get(rec["id"], ""))
    if rec.get("status") != "INVESTIGATING" or run is None or not run.plan or run.status != "finished":
        return None
    times = [e.timestamp for e in _store().history(rec["id"])] + \
            [e.timestamp for e in _store().history(f"AGENT-{run.run_id}")]
    last = max(times, default=datetime.fromisoformat(rec["opened_at"]))
    return last + timedelta(minutes=_timeout_minutes())


def _deadline(incident_id: str) -> datetime | None:
    with _LOCK:
        rec = _OPS.get(incident_id)
    if rec is not None:
        return _advanced_deadline(rec)
    from app.api.incidents import SERVICE
    try:
        return SERVICE.approval_deadline(incident_id, _timeout_minutes())
    except DomainError:
        return None


def _expire_approvals(force: bool = False) -> None:
    """Section 20: an approval request that times out escalates to a person; it never auto-approves.
    Checked whenever the console is read (the UI polls every few seconds), at most every 5 seconds."""
    global _LAST_SWEEP
    if not force and time.time() - _LAST_SWEEP < 5:
        return
    _LAST_SWEEP = time.time()
    from app.api import incidents
    minutes = _timeout_minutes()
    with _LOCK:
        linked, ops = list(_LINKS), list(_OPS.values())
    for inc in linked:
        if inc in _OPS:
            continue
        with incidents._LOCK:
            try:
                incidents.SERVICE.expire_approval(inc, minutes)
            except DomainError:
                pass
    now = incidents.SERVICE.clock()  # one clock for every timeout (the Clock port)
    for rec in ops:
        deadline = _advanced_deadline(rec)
        if deadline is not None and now >= deadline:
            rec["status"] = "ESCALATED"
            agent_api._append(rec["id"], EventType.INCIDENT_ESCALATED, "platform",
                              f"no decision within {minutes} minutes: the approval timed out and was escalated to a "
                              f"person; nothing was approved automatically", {"reason": "approval_timeout"})
            _save_ops(rec)


def _ensure_restored() -> None:
    """After a restart, rebuild the inbox, the agent runs and the replay cards from the database
    (incidents, budgets and history survive refresh and restart, Section 15)."""
    global _RESTORED, _N
    if _RESTORED:
        return
    with _LOCK:
        if _RESTORED:
            return
        _RESTORED = True
        top = 0
        for rec in _store().list_console("ops"):
            _OPS.setdefault(rec["id"], rec)
            try:
                top = max(top, int(rec["id"].rsplit("-", 1)[1]))
            except (ValueError, IndexError):
                pass
        for doc in _store().list_console("link"):
            inc, run_id = doc["incident"], doc.get("run_id") or ""
            if agent_api.get_run_or_none(run_id) is None and run_id:
                run = agent_api.restore_run(run_id, doc["scenario"], (doc.get("run") or {}).get("planner") or "rules",
                                            inc, doc.get("end"), (doc.get("run") or {}).get("started_at"))
                if run is not None:
                    with agent_api._LOCK:
                        agent_api._RUNS[run_id] = run
            _LINKS.setdefault(inc, run_id)
            wid = doc.get("id") or f"W-{doc['scenario']}-restored"
            if wid not in _WATCHES:
                _WATCHES[wid] = {**doc, "id": wid, "status": "done" if doc.get("status") != "error" else "error",
                                 "delay": 0, "restored": True}
            try:
                top = max(top, int(wid.rsplit("-", 1)[1]))
            except (ValueError, IndexError):
                pass
        _N = itertools.count(top + 1)  # new ids never reuse a saved one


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
            _save_link(w)
    except Exception as e:  # a replay bug must not take the API down
        w.update(status="error", reason=str(e))
        _save_link(w)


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
    w.update(incident=incident_id, run_id=run.run_id, end=tick.get("point"))
    if w["kind"] != "baseline":
        _save_ops(rec)
    _save_link(w)


@router.post("/operator/replay")
def replay(body: ReplayBody) -> dict:
    _ensure_restored()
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
    _ensure_restored()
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
    _ensure_restored()
    _expire_approvals()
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
    _ensure_restored()
    _expire_approvals()
    deadline = _deadline(incident_id)
    approval = {"timeout_minutes": _timeout_minutes(), "deadline": deadline.isoformat()} if deadline else None
    run = agent_api.get_run_or_none(_LINKS.get(incident_id, ""))
    with _LOCK:
        ops = _OPS.get(incident_id)
    if ops:
        from app.api.incidents import STORE
        events = [{"type": e.event_type.value, "actor": e.actor, "at": e.timestamp.isoformat(), "note": e.note}
                  for e in STORE.history(incident_id)]
        return {"kind": "advanced", "incident": {**ops, "status": _item(ops, "advanced")["status"]},
                "history": events, "agent": agent_api.run_state(run) if run else None, "approval": approval}
    from app.api.incidents import SERVICE, _case, _plan
    state = SERVICE.state(incident_id)
    case = _case(incident_id)
    return {"kind": "baseline", "incident": state, "history": state["history"], "plan": _plan(case),
            "before_rate": case.before_rate, "burn": case.burn, "budget_consumed": case.budget_consumed,
            "agent": agent_api.run_state(run) if run else None, "approval": approval}


class Decision(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("sre-on-call", max_length=40)
    decision: Literal["approve", "reject", "edit"]
    action: str | None = Field(None, max_length=40)
    target: str | None = Field(None, max_length=200)
    note: str = Field("", max_length=500)


@router.post("/operator/incidents/{incident_id}/decision")
def decide(incident_id: str, body: Decision) -> dict:
    _ensure_restored()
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
        from app.api.incidents import hourly_allowance
        limit = hourly_allowance(plan["action"]) if plan["action"] != "escalate" else None
        if limit:
            agent_api._append(incident_id, EventType.ACTION_REFUSED, "platform", limit,
                              {"plan": plan, "guard": "hourly-action-budget"})
            raise DomainError(ErrorCode.INVALID_TRANSITION, "The hourly action budget is used up.", limit)
        level = agent_api.controls()["autonomy"]
        if level is None:  # only when unset; an explicit L0 must stay L0 (observe only)
            level = agent_api._config().safety.default_autonomy
        decision, why = policy_decision(plan["action"], int(level), agent_api.kill_on())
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
    _save_ops(rec)
    return incident(incident_id)


# ---------- manager view ----------

@router.get("/operator/budget")
def budget() -> dict:
    """Remaining 30-day error budget and which incidents consume it."""
    _ensure_restored()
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
    from pathlib import Path
    cases = json.loads((ROOT / "tests" / "acceptance" / "cases-part1.json").read_text(encoding="utf-8"))["cases"]
    out = {c["id"]: c["attribution"] for c in cases if isinstance(c.get("attribution"), dict)}
    out["P"] = {"declined": True}  # Section 21: calibrated "insufficient evidence"
    from app.api.custom import registry  # new incidents carry their own answer key
    for sid, m in registry().items():
        exp = json.loads(Path(m["file"]).read_text(encoding="utf-8")).get("expected")
        if isinstance(exp, dict):
            out[sid] = {"declined": True} if exp.get("declined") else {"object": exp["object"], "field": exp["field"]}
    return out


@router.get("/operator/calibration")
def calibration(run_rules: bool = Query(False, description="First run the rules agent on every recording")) -> dict:
    """R14: how often the agent's attribution matched the published answer, how often it correctly
    declined, and whether every cited evidence id exists. Advanced ground truth is withheld by the
    organisers, so I-O and Q count only for evidence validity."""
    _ensure_restored()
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
            "note": "Scored against tests/acceptance/cases-part1.json (A-H), Section 21 (P) and the answer keys "
                    "of the new incidents (X*, U*, G*). Ground truth for the other advanced scenarios is held by "
                    "the organisers."}


# ---------- dashboard: live feed, activity, service health ----------

_FEED: dict = {}


def _feed_raw() -> dict:
    """Recording I's 72 hours of counters; its first 60 hours are healthy (worst 1-hour error rate
    0.04%), so the quiet dashboard replays that stretch, labelled as replayed telemetry."""
    if "raw" not in _FEED:
        from adapters.telemetry.evidence import load_advanced
        raw = load_advanced(agent_api.ADVANCED / "scenario-I.json")
        edge = [c for c in raw["counters"] if c["name"] == "istio_requests_total"
                and c["labels"].get("reporter") == "destination" and c["labels"].get("destination_service") == "payments-api"
                and not ({"pod", "route"} & set(c["labels"]))]
        buckets = {c["labels"]["le"]: c["values"] for c in raw["counters"]
                   if c["name"] == "istio_request_duration_milliseconds_bucket"}
        _FEED["raw"] = {"edge": edge, "buckets": buckets, "points": raw["window"]["points"]}
    return _FEED["raw"]


def _p95(buckets: dict, e: int) -> float | None:
    from adapters.telemetry.evidence import _increase
    inc = {le: _increase(v, e, 1) or 0.0 for le, v in buckets.items()}
    total = inc.get("+Inf") or 0.0
    if not total:
        return None
    target, lo, below = 0.95 * total, 0.0, 0.0
    for le in ("100", "300", "1000"):
        hi, upto = float(le), inc.get(le, 0.0)
        if upto >= target:
            return round(lo + (hi - lo) * (target - below) / max(upto - below, 1e-9), 1)
        lo, below = hi, upto
    return 1000.0


@router.get("/operator/telemetry")
def telemetry(minutes: int = Query(60, ge=10, le=240)) -> dict:
    """Edge requests, error rate and p95 latency per minute for the last `minutes`, plus the 1-hour burn.
    Replayed from a healthy stretch of a recording and mapped onto the wall clock."""
    from adapters.telemetry.evidence import _increase
    f = _feed_raw()
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    span = 3600  # minutes of healthy data used, then it loops
    base = int(now.timestamp() // 60) % span + 240
    allowed = 1 - agent_api._config().default_objective.objective
    points = []
    for k in range(minutes - 1, -1, -1):
        e = base - k
        tot = sum((_increase(c["values"], e, 1) or 0.0) for c in f["edge"])
        err = sum((_increase(c["values"], e, 1) or 0.0) for c in f["edge"] if c["labels"]["response_code"].startswith("5"))
        points.append({"at": (now - timedelta(minutes=k)).isoformat(), "requests": int(tot),
                       "error_rate": round(err / tot, 6) if tot else 0.0, "p95_ms": _p95(f["buckets"], e)})
    tot_h = sum((_increase(c["values"], base, 60) or 0.0) for c in f["edge"])
    err_h = sum((_increase(c["values"], base, 60) or 0.0) for c in f["edge"] if c["labels"]["response_code"].startswith("5"))
    rate_h = err_h / tot_h if tot_h else 0.0
    return {"source": "Replayed telemetry: a healthy stretch of recording I (payments-api at the edge), "
                      "mapped onto the wall clock. Not live production data.",
            "service": "payments-api", "objective": 1 - allowed, "points": points,
            "error_rate_1h": round(rate_h, 6), "burn_1h": round(rate_h / allowed, 2) if allowed else None}


def _kind(actor: str) -> str:
    a = (actor or "").lower()
    if a.startswith(("agent", "reasoning")):
        return "ai"
    if a.startswith("guardrail"):
        return "guardrail"
    if a.startswith(("platform", "system", "safety", "detector", "lifecycle", "calibration")):
        return "platform"
    return "human"


@router.get("/operator/activity")
def activity(limit: int = Query(80, ge=1, le=500)) -> list[dict]:
    """The audit log across every incident, newest first, with who acted: a person, the AI agent,
    a guardrail or the platform. Refusals are marked so 'what the system refused' is visible."""
    _ensure_restored()
    from app.api.incidents import STORE
    with _LOCK:
        by_run = {f"AGENT-{run}": inc for inc, run in _LINKS.items()}
    refused = {EventType.ACTION_REFUSED.value, "action_blocked", EventType.AGENT_STOPPED.value}
    out = []
    for e in STORE.recent(limit):
        if e.entity_id == "AGENT-CORRECTIONS":
            continue  # the same correction is also on the run
        ref = by_run.get(e.entity_id, e.entity_id)
        kind = _kind(e.actor)
        if e.event_type.value == "agent_step" and (e.data.get("guardrail") or {}).get("decision") == "rejected":
            kind = "guardrail"
        out.append({"id": e.id, "at": e.timestamp.isoformat(), "actor": e.actor, "kind": kind,
                    "type": e.event_type.value, "ref": ref, "note": e.note,
                    "refused": e.event_type.value in refused or kind == "guardrail"})
    return out


@router.get("/operator/services")
def services() -> list[dict]:
    """The service directory with each service's state from open incidents."""
    cfg = agent_api._config()
    failing, degraded = {}, set()
    for item in inbox():
        if item["resolved"]:
            continue
        run = agent_api.get_run_or_none(_LINKS.get(item["id"], ""))
        callee = ((run.view.hint or {}).get("callee") if run else None) or ""
        change = ((run.attribution or {}).get("change") or {}) if run else {}
        target = str(change.get("target") or "").split("/")[-1]
        for s in cfg.services:
            tok = s.id.removesuffix("-service").split("-")[0]
            # the called service, or the object the cause changed (DestinationRule kyc-service, VirtualService payments-to-kyc)
            if s.id == callee or (target and (target == s.id or target.split("-")[-1] == tok)):
                failing.setdefault(s.id, item["id"])
        degraded |= {"gateway-edge", "payments-api"}
    out = []
    for s in cfg.services:
        state = "failing" if s.id in failing else "degraded" if s.id in degraded else "healthy"
        out.append({"id": s.id, "owner": s.owner, "edge_path": s.on_edge_path, "state": state,
                    "incident": failing.get(s.id)})
    return out


@router.get("/operator/exclusions")
def exclusions(limit: int = 8) -> dict:
    """R1 per service on the dashboard: for each recording replayed here, the user-visible indicator at the
    edge and how many requests each exclusion rule removed, computed from the recording's request rows.
    Recordings that carry only counters (I-Q) have no request rows, so they are listed but not counted."""
    limit = min(max(limit, 1), 30)
    _ensure_restored()
    from app.api.main import CONFIG, _indicator
    from core.analysis.exclusions import enabled_rules
    advanced = {str(e["id"]) for e in agent_api._advanced_entries()}
    with _LOCK:
        order = [w["scenario"] for w in reversed(list(_WATCHES.values())) if w.get("scenario")]
    seen, rows, skipped = set(), [], []
    for sid in order:
        if sid in seen or len(rows) >= limit:
            continue
        seen.add(sid)
        if sid in advanced or sid == "R":
            skipped.append(sid)
            continue
        try:
            ind = _indicator("corrected", sid, None)
        except DomainError:
            continue
        req, burn = ind["requests"], ind["burn"]
        removed = {e["rule"]: e["removed"] for e in req["exclusions"]}
        rows.append({"scenario": sid, "title": ind["scenario"]["title"], "service": ind["service"],
                     "requests": req["total"], "seen": req["total"] + sum(removed.values()),
                     "user_error_rate": req["user_error_rate"], "raw_error_rate": req["raw_error_rate"],
                     "burn": burn["single_window"], "firing_tiers": burn["firing_tiers"],
                     "budget_remaining": burn["budget_remaining"], "removed": removed,
                     "agrees": ind["metrics"]["agrees"]})
    rules = [{"id": r.id, "condition": r.condition, "reason": r.reason} for r in enabled_rules(CONFIG)]
    totals = {r["id"]: sum(x["removed"].get(r["id"], 0) for x in rows) for r in rules}
    return {"rules": rules, "rows": rows, "totals": totals, "counters_only": skipped,
            "ladder": [{"tier": t.tier, "threshold": t.threshold, "long": t.long_window_minutes,
                        "short": t.short_window_minutes} for t in CONFIG.burn_ladder],
            "source": "Computed from each replayed recording's request rows, rules from config/platform.toml [exclusions]."}


# ---------- reset: start clean before a presentation, without destroying the audit log ----------

class ResetBody(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("sre-on-call", max_length=40)
    reason: str = Field("", max_length=300)
    confirm: str = Field(..., description='Must be "RESET"')
    include_uploads: bool = False


@router.post("/platform/reset")
def reset(body: ResetBody) -> dict:
    """Archive the audit log and start a new one; forget open incidents, replays and agent runs.
    Nothing is deleted: the old log (and, if asked, uploaded and generated incidents) moves to an
    archive folder. Autonomy and the kill switch are carried over, so a reset never loosens safety."""
    from app.api import custom, incidents, main
    if body.confirm != "RESET":
        raise DomainError(ErrorCode.INVALID_INPUT, 'Type RESET to confirm.', "The reset needs confirm=\"RESET\".")
    with _LOCK:
        busy = [w["id"] for w in _WATCHES.values() if w["status"] in ("watching", "detected")]
    with agent_api._LOCK:
        busy += [r.run_id for r in agent_api._RUNS.values() if r.status == "running"]
    if busy:
        raise DomainError(ErrorCode.INVALID_TRANSITION, "A replay or an agent run is still going.",
                          f"Wait for it to finish, or press the kill switch first: {', '.join(busy[:5])}.")

    before = agent_api.controls()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    store = incidents.STORE
    folder = (custom.uploads_dir().parent if store.path == ":memory:" else Path(store.path).parent) / "archive"
    with incidents._LOCK, _LOCK, agent_api._LOCK:
        archived = store.rotate(folder / f"ops-{stamp}.sqlite3")
        incidents._CASES.clear()
        _WATCHES.clear()
        _OPS.clear()
        _LINKS.clear()
        agent_api._RUNS.clear()
        agent_api._THREADS.clear()
        agent_api._CONTROLS = None
    moved_files = 0
    if body.include_uploads:
        up = custom.uploads_dir()
        dest = folder / f"uploads-{stamp}"
        for p in sorted(up.glob("scenario-*.json")):
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dest / p.name))
            moved_files += 1
        with custom._LOCK:
            custom._REGISTRY = None
    for f in (main._scenario, main._attribution, main._impact, main._indicator):
        f.cache_clear()  # an id such as U1 may now name a different file

    # the new log starts with the reset itself, then the safety settings carried over
    note = (f"demo data reset by {body.actor} ({body.role})" + (f": {body.reason}" if body.reason else "")
            + (f"; previous audit log archived at {archived}" if archived else "")
            + (f"; {moved_files} uploaded or generated incident files archived" if moved_files else ""))
    agent_api._append(agent_api.PLATFORM, EventType.DATA_ARCHIVED, body.actor, note,
                      {"archived_log": archived, "archived_uploads": moved_files, "role": body.role})
    default = agent_api._config().safety.default_autonomy
    if before["autonomy"] != default:
        agent_api._append(agent_api.PLATFORM, EventType.AUTONOMY_CHANGED, body.actor,
                          f"autonomy L{before['autonomy']} carried over from the archived log",
                          {"level": before["autonomy"], "previous": default, "role": body.role, "reason": "carried over on reset"})
    if before["kill_switch"]:
        agent_api._append(agent_api.PLATFORM, EventType.KILL_SWITCH, body.actor,
                          "kill switch stays pressed: carried over from the archived log",
                          {"on": True, "role": body.role, "reason": "carried over on reset"})
    with agent_api._LOCK:
        agent_api._CONTROLS = None
    return {"reset": True, "archived_log": archived, "archived_uploads": moved_files,
            "controls": agent_api.controls()}
