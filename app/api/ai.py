"""AI analysis endpoints (Section 7): what the model reads in the evidence, checked by the
guardrails, compared with the rules, and correctable by the operator.

GET  /scenarios/{id}/ai              run (or reuse) the analysis for one scenario
POST /scenarios/{id}/ai/corrections  record an operator correction of the model's suggestion
GET  /ai/faults                      the organizers' bad model outputs the fault adapter can replay

Which adapter runs comes from REASONING_ADAPTER in .env (llm, rules or fault); the query
parameter "adapter" overrides it so the port can be swapped live during the demo.
The model does not choose actions. Its checked answer feeds one guard in the safety chain
(ai-review), which can only add caution: it holds a change the model reads as a deliberate
mitigation, or when the model and the rules disagree, or when there is no checked answer.

Owner: Adil.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from adapters.reasoning.fault import FaultReasoning, fault_ids
from adapters.reasoning.llm import LlmReasoning
from adapters.reasoning.rules import RulesReasoning
from adapters.telemetry.safety_inputs import decision_time, revision_for, safety_context
from app.settings import ROOT, load_env
from core.model.errors import DomainError, ErrorCode
from core.model.incident import EventType, FailureMode, HistoryEvent
from core.safety.api import plan_ladder
from core.safety.guardrails import check_output, compare_with_rules

load_env()
router = APIRouter()
Reading = Literal["corrected", "part1"]
Adapter = Literal["llm", "rules", "fault"]
FAULTS = ROOT / "fixtures" / "agentic" / "llm-faults.json"
PLACEHOLDERS = {"", "your-key-here", "model-id-here"}
CORRECTABLE = ("intent", "failure_mode", "caller", "callee", "narrative")

_CACHE: dict[tuple, dict] = {}
_SEEN: dict[tuple, dict[str, int]] = {}
_LOCK = threading.RLock()


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return None if value in PLACEHOLDERS else value


def _adapter(name: str | None, fault: str | None):
    name = name or _env("REASONING_ADAPTER") or "llm"
    if name == "rules":
        return RulesReasoning()
    if name == "fault":
        try:
            return FaultReasoning(FAULTS, fault or "LLM-F1")
        except KeyError as e:
            raise DomainError(ErrorCode.NOT_FOUND, str(e.args[0]), "Use an id from GET /ai/faults.") from e
    return LlmReasoning(_env("LLM_API_KEY"), _env("LLM_MODEL"), _env("LLM_BASE_URL"))


def _packet(s, now: datetime) -> dict:
    """The evidence the model reads. Raw records only: the rules' conclusions are left out, so
    the model's reading is independent and disagreements mean something."""
    return {
        "failure_modes": [m.value for m in FailureMode],
        "services": s.context.get("services", []),
        "edge_path": s.context.get("edge_path"),
        "decision_time": now.isoformat(),
        "revisions": [{"id": r.id, "object": f"{r.object_kind}/{r.object_name}", "field": r.field,
                       "previous_value": r.previous_value, "current_value": r.current_value,
                       "author": r.author, "committed_at": r.committed_at.isoformat(),
                       "minutes_before_decision": int((now - r.committed_at).total_seconds() // 60),
                       "commit_message": r.message} for r in s.revisions][:20],
        "logs": [{"id": l.id, "service": l.service, "level": l.level, "message": l.message,
                  "attributes": l.attributes} for l in s.logs][:40],
        "spans": [{"id": p.id, "trace_id": p.trace_id, "span_id": p.span_id, "parent": p.parent_span_id,
                   "service": p.service, "kind": p.span_kind, "status": p.status_code,
                   "attributes": p.attributes} for p in s.spans][:40],
        "metrics": [{"id": m.id, "name": m.name, "labels": m.labels, "value": m.value} for m in s.metrics][:40],
    }


def _history(entity: str) -> list[dict]:
    from app.api.incidents import STORE
    return [{"id": e.id, "type": e.event_type.value, "actor": e.actor, "at": e.timestamp.isoformat(),
             "note": e.note, "data": e.data} for e in STORE.history(entity)]


def _append(entity: str, kind: EventType, actor: str, note: str, data: dict) -> None:
    from app.api.incidents import STORE
    with _LOCK:
        STORE.append(HistoryEvent(STORE.next_event_id(), entity, kind, actor,
                                  datetime.now(timezone.utc), note, data))


def _entity(reading: str, scenario_id: str) -> str:
    return f"AI-{scenario_id}" + ("-P1" if reading == "part1" else "")


def _analyse(reading: str, scenario_id: str, adapter_name: str | None, fault: str | None) -> dict:
    from app.api.main import CONFIG, _attribution, _impact, _scenario
    from app.api.summary import _why
    from core.analysis.classify import classify

    s = _scenario(reading, scenario_id)
    now = decision_time(s)
    cause = _attribution(reading, scenario_id)[0]
    rev = revision_for(s, cause)
    cls = classify(s.metrics, s.logs, s.spans, reading)
    radius = _impact(reading, scenario_id)[0]
    plan = plan_ladder(f"INC-{s.id}", cause, radius, CONFIG)
    ctx = safety_context(s, rev, CONFIG)
    ids = {x.id for group in (s.metrics, s.logs, s.spans, s.revisions) for x in group}
    rules = {"failure_mode": cls.mode.value, "caller": cls.reporter, "callee": cls.upstream,
             "plan_first": plan.actions[0].action}

    packet = _packet(s, now)
    hints = {"mode": cls.mode.value, "caller": cls.reporter, "callee": cls.upstream,
             "narrative": _why(cause, rev, now, cls.reporter, cls.upstream), "log_reading": cls.explanation,
             "evidence": [e.ref_id for e in cause.evidence if e.ref_id in ids] or sorted(cls.evidence("log"))[:3],
             "change": {"message": rev.message} if rev else None,
             "emergency_pattern": ctx.emergency_pattern or CONFIG.safety.emergency_pattern}
    adapter = _adapter(adapter_name, fault)
    out = adapter.analyze(packet, hints)

    result = {"source": out["source"], "model": out["model"], "note": out.get("note"), "rules": rules, "input": packet,
              "expected_guardrail": out.get("expected_guardrail"), "raw": out.get("raw"),
              "ai": None, "guardrail": None, "problems": [], "disagreements": []}
    if out["status"] != "ok":
        result.update(status="unavailable", problems=[out["error"]])
    else:
        raw = out["raw"]
        try:
            parsed, err = json.loads(raw), None
        except ValueError as e:
            parsed, err = None, str(e)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        with _LOCK:
            seen = _SEEN.setdefault((reading, scenario_id), {})
            before = seen.get(digest, 0)
            seen[digest] = before + 1
        check = check_output(parsed, err, ids, {m.value for m in FailureMode}, before)
        if check.accepted:
            result.update(status="rules" if out["source"] == "rules" else "ok", ai=check.cleaned)
        else:
            result.update(status="rejected", guardrail=check.guardrail, problems=list(check.problems))

    entity = _entity(reading, scenario_id)
    if result["status"] in ("ok", "rules"):
        _append(entity, EventType.AI_ANALYZED, f"reasoning:{result['source']}",
                f"{result['model']}: intent {result['ai']['intent']}, mode {result['ai']['failure_mode']}",
                {"answer": result["ai"]})
    else:
        what = (f"rejected by the {result['guardrail']} guardrail" if result["status"] == "rejected"
                else "model unavailable")
        _append(entity, EventType.AI_REJECTED, f"reasoning:{result['source']}",
                f"{result['model']}: {what}; manual review. {'; '.join(result['problems'])}"[:500],
                {"raw": (result["raw"] or "")[:2000], "problems": result["problems"]})
    return result


def _view(result: dict, reading: str, scenario_id: str) -> dict:
    """Apply the operator's corrections (latest per field wins) and recompute what follows."""
    history = _history(_entity(reading, scenario_id))
    corrections = [h for h in history if h["type"] == EventType.AI_CORRECTED.value]
    effective = dict(result["ai"]) if result["ai"] else None
    if effective:
        for c in corrections:
            effective[c["data"]["field"]] = c["data"]["value"]
    r = result["rules"]
    disagreements = (compare_with_rules(effective, r["failure_mode"], r["caller"], r["callee"], r["plan_first"])
                     if effective else [])
    manual = result["status"] in ("unavailable", "rejected") or any(
        d["effect"].startswith("manual review") for d in disagreements)
    needs_person = any(d["effect"].startswith("a person must approve") for d in disagreements)
    return {**result, "effective": effective, "disagreements": disagreements, "manual_review": manual,
            "needs_person": needs_person, "corrections": corrections, "history": history}


@router.get("/scenarios/{scenario_id}/ai")
def ai_analysis(scenario_id: str, reading: Reading = Query("corrected"), adapter: Adapter | None = Query(None),
                fault: str | None = Query(None, max_length=16), refresh: bool = Query(False)) -> dict:
    name = adapter or _env("REASONING_ADAPTER") or "llm"
    if name == "fault" and not fault:
        fault = "LLM-F1"
    key = (reading, scenario_id, name, fault if name == "fault" else None)
    with _LOCK:
        cached = None if refresh else _CACHE.get(key)
    if cached is None:
        cached = _analyse(reading, scenario_id, name, fault)
        with _LOCK:
            _CACHE[key] = cached
    return {"scenario": scenario_id, "reading": reading, "adapter": name, **_view(cached, reading, scenario_id)}


def review(reading: str, scenario_id: str, adapter: str | None = None, fault: str | None = None) -> dict:
    """The AI review the safety chain's ai-review guard reads: the checked answer (with the
    operator's corrections applied), or why there is none. Reuses the cached analysis."""
    try:
        v = ai_analysis(scenario_id, reading, adapter, fault, False)
    except DomainError:
        raise
    except Exception as e:  # the safety chain must still run if the AI step breaks
        return {"status": "unavailable", "source": adapter or "llm", "problems": [f"AI step failed: {e}"]}
    eff = v["effective"] or {}
    corrected = [c for c in v["corrections"] if c["data"]["field"] == "intent"]
    return {"status": v["status"], "source": v["source"], "model": v["model"], "guardrail": v["guardrail"],
            "problems": v["problems"], "intent": eff.get("intent"), "intent_reason": eff.get("intent_reason", ""),
            "narrative": eff.get("narrative"), "disagreements": v["disagreements"],
            "corrected_by": corrected[-1]["actor"] if corrected else None}


class Correction(BaseModel):
    actor: str = Field(min_length=1, max_length=64)
    field: Literal["intent", "failure_mode", "caller", "callee", "narrative"]
    value: str = Field(min_length=1, max_length=1200)
    note: str = Field("", max_length=500)


@router.post("/scenarios/{scenario_id}/ai/corrections")
def correct(scenario_id: str, body: Correction, reading: Reading = Query("corrected")) -> dict:
    from app.api.main import _scenario
    _scenario(reading, scenario_id)  # unknown scenario ids are errors
    if body.field == "intent" and body.value not in ("mistake", "deliberate_mitigation", "unclear"):
        raise DomainError(ErrorCode.INVALID_INPUT, "intent must be mistake, deliberate_mitigation or unclear.",
                          "Pick one of the three values.")
    if body.field == "failure_mode" and body.value not in {m.value for m in FailureMode}:
        raise DomainError(ErrorCode.INVALID_INPUT, f"Unknown failure mode {body.value!r}.",
                          "Use one of the listed failure modes.")
    _append(_entity(reading, scenario_id), EventType.AI_CORRECTED, body.actor,
            f"{body.actor} corrected {body.field} to {body.value!r}" + (f": {body.note}" if body.note else ""),
            {"field": body.field, "value": body.value, "note": body.note})
    return {"recorded": True, "corrections": [h for h in _history(_entity(reading, scenario_id))
                                              if h["type"] == EventType.AI_CORRECTED.value]}


@router.get("/ai/faults")
def faults() -> list[dict]:
    return fault_ids(FAULTS)
