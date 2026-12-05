"""Agent endpoints (R15, R16): run the bounded agent on an incident, watch its trajectory step by
step, answer its question, correct its attribution, and the platform controls (autonomy level and
kill switch).

GET  /agent/incidents                 incidents the agent can investigate (A-H baseline, I-Q advanced, R faulty model)
POST /agent/runs                      start a run: {"scenario": "Q", "planner": "llm" | "rules" | "fault"}
GET  /agent/runs                      runs so far
GET  /agent/runs/{id}                 one run with its full trajectory (rebuilt from the audit log after a restart)
POST /agent/runs/{id}/answer          answer the agent's NEEDS_REVIEW question
POST /agent/runs/{id}/correction      correct the agent's attribution; reused by later runs (R14)
GET  /platform/controls               autonomy level and kill switch
POST /platform/controls               change them (recorded with person, time and reason)

Every step is an agent_step event in the audit log. The agent never writes incident state.

Owner: Adil.
"""

from __future__ import annotations

import itertools
import os
import threading
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from adapters.reasoning.agent_planners import FaultPlanner, LlmPlanner, RulesPlanner
from adapters.telemetry.evidence import advanced_view, baseline_view, load_advanced
from agent.loop import AgentRun
from agent.trajectory import Step
from app.settings import ROOT, load_env
from core.model.errors import DomainError, ErrorCode
from core.model.incident import EventType, FailureMode, HistoryEvent

load_env()
router = APIRouter()
ADVANCED = ROOT / "fixtures" / "advanced"
FAULTS = ROOT / "fixtures" / "agentic" / "llm-faults.json"
PLACEHOLDERS = {"", "your-key-here", "model-id-here"}
MODES = [m.value for m in FailureMode] + ["latency_degradation", "upstream_dependency"]
PLATFORM = "PLATFORM"

_RUNS: dict[str, AgentRun] = {}
_THREADS: dict[str, threading.Thread] = {}
_LOCK = threading.RLock()
_COUNTER = itertools.count(1)
_CONTROLS: dict | None = None


def _store():
    from app.api.incidents import STORE
    return STORE


def _config():
    from app.api.main import CONFIG
    return CONFIG


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return None if value in PLACEHOLDERS else value


def _append(entity: str, kind: EventType, actor: str, note: str, data: dict) -> None:
    store = _store()
    with _LOCK:
        store.append(HistoryEvent(store.next_event_id(), entity, kind, actor, datetime.now(timezone.utc),
                                  note[:500], data))


# ---------- platform controls: autonomy and kill switch ----------

def controls() -> dict:
    """Current autonomy and kill switch, rebuilt from the audit log on first use."""
    global _CONTROLS
    with _LOCK:
        if _CONTROLS is None:
            state = {"autonomy": _config().safety.default_autonomy, "kill_switch": False,
                     "changed_by": None, "changed_at": None, "reason": None}
            for e in _store().history(PLATFORM):
                if e.event_type == EventType.KILL_SWITCH:
                    state["kill_switch"] = bool(e.data.get("on"))
                elif e.event_type == EventType.AUTONOMY_CHANGED:
                    state["autonomy"] = int(e.data.get("level", state["autonomy"]))
                state.update(changed_by=e.actor, changed_at=e.timestamp.isoformat(), reason=e.data.get("reason"))
            _CONTROLS = state
        return dict(_CONTROLS)


def kill_on() -> bool:
    return controls()["kill_switch"]


def effective_autonomy(requested: int | None = None) -> int | None:
    """The autonomy the safety chain should use: L0 while the kill switch is on."""
    if kill_on():
        return 0
    return requested


class ControlsBody(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("sre-on-call", max_length=40)
    reason: str = Field("", max_length=300)
    autonomy: int | None = Field(None, ge=0, le=3)
    kill_switch: bool | None = None


def _controls_view() -> dict:
    """Controls plus what the settings page shows about the agent. Never the key itself."""
    from agent.budget import Limits
    lim = Limits()
    from app.api.incidents import actions_last_hour
    return {**controls(), "actions": actions_last_hour(), "agent": {
        "planner_default": _env("REASONING_ADAPTER") or "llm", "model": _env("LLM_MODEL"),
        "llm_configured": bool(_env("LLM_API_KEY")),
        "limits": {"steps": lim.max_steps, "tool_calls": lim.max_tool_calls, "tokens": lim.max_tokens,
                   "seconds": lim.max_seconds, "identical_replies": lim.max_identical}}}


@router.get("/platform/controls")
def get_controls() -> dict:
    return _controls_view()


@router.post("/platform/controls")
def set_controls(body: ControlsBody) -> dict:
    global _CONTROLS
    current = controls()
    if body.kill_switch is not None and body.kill_switch != current["kill_switch"]:
        _append(PLATFORM, EventType.KILL_SWITCH, body.actor,
                f"kill switch {'pressed' if body.kill_switch else 'released'} by {body.actor} ({body.role})"
                + (f": {body.reason}" if body.reason else ""),
                {"on": body.kill_switch, "role": body.role, "reason": body.reason})
    if body.autonomy is not None and body.autonomy != current["autonomy"]:
        _append(PLATFORM, EventType.AUTONOMY_CHANGED, body.actor,
                f"autonomy L{current['autonomy']} -> L{body.autonomy} by {body.actor} ({body.role})"
                + (f": {body.reason}" if body.reason else ""),
                {"level": body.autonomy, "previous": current["autonomy"], "role": body.role, "reason": body.reason})
    with _LOCK:
        _CONTROLS = None
    return _controls_view()


# ---------- evidence views ----------

def _advanced_entries() -> list[dict]:
    import json
    return json.loads((ADVANCED / "index.json").read_text(encoding="utf-8"))["scenarios"]


def view_for(scenario_id: str, end: int | None = None):
    """The agent's evidence for one scenario. R replays the faulty model on scenario A's evidence."""
    from app.api.main import _attribution, _impact, _indicator, _scenario
    from adapters.telemetry.safety_inputs import decision_time, revision_for
    from core.analysis.classify import classify
    from core.safety.api import plan_ladder

    cfg = _config()
    sid = "A" if scenario_id == "R" else scenario_id
    if sid in {str(e["id"]) for e in _advanced_entries()}:
        entry = next(e for e in _advanced_entries() if str(e["id"]) == sid)
        return advanced_view(load_advanced(ADVANCED / entry["file"]), cfg.edge_service,
                             cfg.default_objective.objective, MODES, end)
    s = _scenario("corrected", sid)
    cause = _attribution("corrected", sid)[0]
    rev = revision_for(s, cause)
    cls = classify(s.metrics, s.logs, s.spans, "corrected")
    radius = _impact("corrected", sid)[0]
    plan = plan_ladder(f"INC-{s.id}", cause, radius, cfg)
    first = plan.actions[0]
    ids = {x.id for g in (s.metrics, s.logs, s.spans, s.revisions) for x in g}
    evidence = [e.ref_id for e in cause.evidence if e.ref_id in ids] or (cls.evidence("log") + cls.evidence("metric"))[:4]
    hint = {"change_id": rev.id if rev else None, "failure_mode": cls.mode.value,
            "caller": cls.reporter or "", "callee": cls.upstream or "",
            "mechanism": cause.narrative or cls.explanation, "evidence": evidence[:6],
            "ruled_out": list(cause.ruled_out)[:5], "missing_evidence": list(cause.missing_evidence)[:5],
            "plan": {"action": first.action if first.action in (
                "open_revert_pr", "roll_back", "circuit_break", "escalate") else "escalate",
                "target": first.target, "reason": first.reversibility_note or first.action}}
    return baseline_view(s, _indicator("corrected", sid, None), hint, MODES)


def incidents_catalog() -> list[dict]:
    from app.api.main import _index
    out = [{"id": str(e["id"]), "title": e["title"], "kind": "baseline"} for e in _index("corrected")]
    out += [{"id": str(e["id"]), "title": e["title"], "kind": "advanced"} for e in _advanced_entries()]
    from app.api.custom import catalog_entries
    out += catalog_entries()
    out.append({"id": "R", "title": "Faulty model (scenario A evidence, fault replay)", "kind": "agentic"})
    return out


@router.get("/agent/incidents")
def agent_incidents() -> list[dict]:
    return incidents_catalog()


# ---------- runs ----------

def _corrections() -> list[dict]:
    return [{**e.data, "by": e.actor, "at": e.timestamp.isoformat()}
            for e in _store().history("AGENT-CORRECTIONS") if e.event_type == EventType.AGENT_CORRECTED]


def _planner(name: str, view):
    if name == "fault":
        return FaultPlanner(FAULTS)
    if name == "rules":
        return RulesPlanner(view)
    return LlmPlanner(_env("LLM_API_KEY"), _env("LLM_MODEL"), _env("LLM_BASE_URL"))


def start_agent(scenario_id: str, planner: str | None = None, step_delay: float = 0.4,
                incident: str | None = None, end: int | None = None) -> AgentRun:
    known = {i["id"] for i in incidents_catalog()}
    if scenario_id not in known:
        raise DomainError(ErrorCode.NOT_FOUND, f"Scenario {scenario_id!r} was not found.",
                          f"Known: {', '.join(sorted(known))}.")
    name = planner or ("fault" if scenario_id == "R" else (_env("REASONING_ADAPTER") or "llm"))
    if name not in ("llm", "rules", "fault"):
        name = "llm"
    view = view_for(scenario_id, end)
    run_id = f"RUN-{scenario_id}-{datetime.now(timezone.utc).strftime('%H%M%S')}-{next(_COUNTER)}"
    entity = f"AGENT-{run_id}"
    incident = incident or f"scenario {scenario_id}"

    def record(step: Step) -> None:
        kind = EventType.AGENT_STOPPED if step.kind == "stopped" else EventType.AGENT_STEP
        _append(entity, kind, f"agent:{step.planner}", step.summary() + (f": {step.note}" if step.note else ""),
                {**step.as_dict(), "result": _trim(step.result)})
        if step.flags:
            for f in step.flags:
                _append(entity, EventType.INJECTION_FLAGGED, "guardrail:input",
                        f"suspected prompt injection in {f['record_id']} ({f['where']}): flagged as evidence, not followed",
                        f)

    run = AgentRun(run_id, incident, view, _planner(name, view), RulesPlanner(view), record,
                   lambda: controls()["autonomy"], kill_on, corrections=_corrections(), step_delay=step_delay)
    run.scenario_id, run.planner_name, run.started_at = scenario_id, name, datetime.now(timezone.utc).isoformat()
    with _LOCK:
        _RUNS[run_id] = run
    t = threading.Thread(target=_safe_start, args=(run,), daemon=True)
    _THREADS[run_id] = t
    t.start()
    return run


def _recorder(entity: str):
    def record(step: Step) -> None:
        kind = EventType.AGENT_STOPPED if step.kind == "stopped" else EventType.AGENT_STEP
        _append(entity, kind, f"agent:{step.planner}", step.summary() + (f": {step.note}" if step.note else ""),
                {**step.as_dict(), "result": _trim(step.result)})
        if step.flags:
            for f in step.flags:
                _append(entity, EventType.INJECTION_FLAGGED, "guardrail:input",
                        f"suspected prompt injection in {f['record_id']} ({f['where']}): flagged as evidence, not followed",
                        f)
    return record


def restore_run(run_id: str, scenario_id: str, planner_name: str, incident: str, end: int | None = None,
                started_at: str | None = None) -> AgentRun | None:
    """Event sourcing: rebuild an agent run after an API restart from the steps in the audit log, so the
    console shows the same attribution, plan and question as before. A run the restart cut off is
    escalated to a person (recorded), never silently resumed."""
    from dataclasses import fields
    events = [e for e in _store().history(f"AGENT-{run_id}")
              if e.event_type in (EventType.AGENT_STEP, EventType.AGENT_STOPPED)]
    if not events:
        return None
    try:
        view = view_for(scenario_id, end)
    except Exception:  # the scenario file is gone (archived upload): the trail stays in the audit log
        return None
    entity = f"AGENT-{run_id}"
    run = AgentRun(run_id, incident, view, _planner(planner_name, view), RulesPlanner(view), _recorder(entity),
                   lambda: controls()["autonomy"], kill_on, corrections=_corrections())
    run.scenario_id, run.planner_name, run.started_at = scenario_id, planner_name, started_at
    names = {f.name for f in fields(Step)}
    for e in events:
        step = Step(**{k: e.data.get(k) for k in names if k in e.data})
        run.steps.append(step)
        accepted = (step.guardrail or {}).get("decision") == "accepted"
        result = step.result if isinstance(step.result, dict) else {}
        if step.kind in ("tool", "question", "finished", "rejected"):
            run.usage.steps += 1
            run.usage.tokens += int(step.tokens or 0)
        if step.kind == "tool":
            run.usage.tool_calls += 1
        if step.kind == "rejected":
            run.history.append({"rejected": (step.guardrail or {}).get("problems"), "layer": (step.guardrail or {}).get("layer")})
        elif step.kind == "answer":
            run.history.append({"operator_answer": (result or {}).get("answer"), "by": step.thought.split(" answered")[0]})
            run.status, run.question = "running", None
        elif step.kind == "degraded":
            run.degraded, run.planner = step.note, run.fallback
        elif step.kind == "stopped":
            run.status = "stopped" if (step.note or "").startswith("kill switch") else "escalated"
            run.stop_reason = step.note
        elif step.tool and accepted:
            if step.tool == "propose_attribution":
                run.attribution = {**step.args, "change": result.get("change"), "declined": result.get("declined")}
            elif step.tool == "propose_plan" and "policy" in result:
                run.plan = {**step.args, "policy": result["policy"], "policy_reason": result.get("policy_reason")}
            run.history.append({"tool": step.tool, "args": step.args, "result": step.result})
            if step.kind == "question":
                run.status, run.question = "needs_review", (step.args or {}).get("question")
            elif step.kind == "finished":
                run.status, run.summary = "finished", (step.args or {}).get("summary")
    run.usage.ended = run.usage.started
    if run.status == "running":
        run._stop("escalated", "the API restarted while this run was going: escalating to a person with the trajectory")
    return run


def _safe_start(run: AgentRun) -> None:
    try:
        run.start()
    except Exception as e:  # an agent bug must never take the API down; it escalates instead
        run.status, run.stop_reason = "escalated", f"agent error: {e}"
        _append(f"AGENT-{run.run_id}", EventType.AGENT_STOPPED, "platform", f"agent error: {e}", {"error": str(e)})


def _trim(result):
    import json
    text = json.dumps(result, default=str)
    return result if len(text) < 6000 else {"truncated": text[:6000]}


def run_state(run: AgentRun) -> dict:
    return {**run.state(), "scenario": run.scenario_id, "planner_name": run.planner_name,
            "started_at": run.started_at, "controls": controls()}


class RunBody(BaseModel):
    scenario: str = Field(..., min_length=1, max_length=8)
    planner: Literal["llm", "rules", "fault"] | None = None
    step_delay: float = Field(0.4, ge=0, le=3)


@router.post("/agent/runs")
def create_run(body: RunBody) -> dict:
    return run_state(start_agent(body.scenario, body.planner, body.step_delay))


@router.get("/agent/runs")
def list_runs() -> list[dict]:
    with _LOCK:
        runs = list(_RUNS.values())
    return [{"run_id": r.run_id, "scenario": r.scenario_id, "incident": r.incident, "status": r.status,
             "planner": r.planner_name, "steps": len(r.steps), "started_at": r.started_at} for r in runs]


def get_run_or_none(run_id: str) -> AgentRun | None:
    with _LOCK:
        return _RUNS.get(run_id)


@router.get("/agent/runs/{run_id}")
def get_run(run_id: str) -> dict:
    run = get_run_or_none(run_id)
    if run is not None:
        return run_state(run)
    events = _store().history(f"AGENT-{run_id}")  # event sourcing: rebuild the trajectory after a restart
    if not events:
        raise DomainError(ErrorCode.NOT_FOUND, f"Agent run {run_id!r} was not found.", "Start a run first.")
    steps = [e.data for e in events if e.event_type in (EventType.AGENT_STEP, EventType.AGENT_STOPPED)]
    last = events[-1]
    return {"run_id": run_id, "status": "replayed from audit log", "steps": steps, "replayed": True,
            "stop_reason": last.note if last.event_type == EventType.AGENT_STOPPED else None,
            "flags": [e.data for e in events if e.event_type == EventType.INJECTION_FLAGGED], "controls": controls()}


class TakeOverBody(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("sre-on-call", max_length=40)
    reason: str = Field("", max_length=300)


@router.post("/agent/runs/{run_id}/takeover")
def take_over(run_id: str, body: TakeOverBody) -> dict:
    """Section 20 human checkpoint: a person takes over a running agent at any step. The agent stops at once
    (a reply still on its way is discarded), and the incident is the person's from here."""
    run = get_run_or_none(run_id)
    if run is None:
        raise DomainError(ErrorCode.NOT_FOUND, f"Agent run {run_id!r} was not found.", "Open the incident again.")
    if run.status not in ("running", "needs_review"):
        raise DomainError(ErrorCode.INVALID_TRANSITION, f"The agent is already {run.status}.",
                          "Only a running or waiting agent can be taken over.")
    step = len(run.steps)
    reason = f"{body.actor} ({body.role}) took over at step {step}: the agent stopped and a person owns the incident" \
             + (f" ({body.reason})" if body.reason else "")
    with _LOCK:
        run._stop("escalated", reason)
    _append(run.incident, EventType.OWNERSHIP_TAKEN, body.actor, reason,
            {"run_id": run_id, "step": step, "role": body.role, "reason": body.reason})
    return run_state(run)


@router.get("/agent/runs/{run_id}/evidence/{record_id}")
def evidence(run_id: str, record_id: str) -> dict:
    """One record the agent could see, by exact id: what an evidence chip previews on hover."""
    run = get_run_or_none(run_id)
    if run is None:
        raise DomainError(ErrorCode.NOT_FOUND, f"Agent run {run_id!r} is not in memory.", "Start a run first.")
    v = run.view
    for kind, items in (("metric", v.metrics), ("log", v.logs), ("span", v.spans), ("change", v.changes)):
        for item in items:
            if item.get("id") == record_id:
                return {"kind": kind, "record": item, "flagged": record_id in run.flagged_ids}
    raise DomainError(ErrorCode.NOT_FOUND, f"Record {record_id!r} is not in this run's evidence.",
                      "Ids are matched exactly, never approximately.")


class AnswerBody(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    answer: str = Field(..., min_length=1, max_length=600)


@router.post("/agent/runs/{run_id}/answer")
def answer(run_id: str, body: AnswerBody) -> dict:
    run = get_run_or_none(run_id)
    if run is None or run.status != "needs_review":
        raise DomainError(ErrorCode.INVALID_TRANSITION, "This run is not waiting for an answer.",
                          "Only a run in NEEDS_REVIEW takes an answer.")
    threading.Thread(target=run.answer, args=(body.answer, body.actor), daemon=True).start()
    return {"accepted": True}


class AgentCorrection(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("service-owner", max_length=40)
    verdict: Literal["confirmed", "not_the_cause", "deliberate_mitigation"]
    note: str = Field("", max_length=500)


@router.post("/agent/runs/{run_id}/correction")
def correct(run_id: str, body: AgentCorrection) -> dict:
    run = get_run_or_none(run_id)
    change = (run.attribution or {}).get("change") if run else None
    if not change:
        raise DomainError(ErrorCode.INVALID_TRANSITION, "This run has no attributed change to correct.",
                          "Wait until the agent proposes an attribution with a change.")
    data = {"run_id": run_id, "target": change["target"], "field": change.get("field"), "change_id": change["id"],
            "verdict": body.verdict, "role": body.role, "note": body.note}
    note = (f"{body.actor} ({body.role}) marked {change['target']} {change.get('field') or ''} as "
            f"{body.verdict.replace('_', ' ')}" + (f": {body.note}" if body.note else ""))
    _append("AGENT-CORRECTIONS", EventType.AGENT_CORRECTED, body.actor, note, data)
    _append(f"AGENT-{run_id}", EventType.AGENT_CORRECTED, body.actor, note, data)
    return {"recorded": True, "corrections": _corrections()}
