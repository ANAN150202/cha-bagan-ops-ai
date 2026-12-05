"""FastAPI app: endpoints from Section 11, health and readiness, scenario replay.

Run from the repo root:
    python -m uvicorn app.api.main:app --reload --port 8000

So far: service directory, objectives, scenario list, the R1 indicator per scenario, and the
incident view (R2 cause with evidence, R3 blast radius and severity, R4 plan, safety verdict per
action), a lookup that opens any evidence record by id, and the R5/R6 runs in incidents.py.

Owner: Adil.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass, replace
from datetime import datetime
from enum import Enum
from functools import lru_cache
from typing import Any, Literal

from fastapi import FastAPI, Query

from adapters.telemetry.fixture_loader import Scenario, load_index, load_scenario
from adapters.telemetry.safety_inputs import decision_time, revision_for, safety_context
from app.api import errors
from app.settings import ROOT, load_config
from core.analysis.api import (blast_radius, burn_ladder, compute_sli, compute_sli_from_metrics,
                               rank_candidates, severity)
from core.model.config import Objective, PlatformConfig
from core.model.errors import DomainError, ErrorCode
from core.model.incident import BurnResult, SliResult
from core.safety.api import blocking_reason, plan_ladder, safety_chain

Reading = Literal["corrected", "part1"]

app = FastAPI(title="CHA-BAGAN OPS AI", version="0.1.0")
errors.install(app)


CONFIG = load_config()


# ---------- data access ----------

def _folder(reading: Reading):
    base = ROOT / CONFIG.fixtures_dir
    return base / "corrected" if reading == "corrected" else base


@lru_cache(maxsize=4)
def _index(reading: Reading) -> tuple[dict, ...]:
    return tuple(load_index(_folder(reading)))


@lru_cache(maxsize=32)
def _scenario(reading: Reading, scenario_id: str) -> Scenario:
    for entry in _index(reading):
        if str(entry.get("id")) == scenario_id:
            return load_scenario(_folder(reading) / entry["file"])
    from app.api.custom import path_for  # uploaded, generated and sample incidents (X*, U*, G*)
    custom = path_for(scenario_id)
    if custom is not None:
        return load_scenario(custom)
    known = ", ".join(str(e.get("id")) for e in _index(reading))
    raise DomainError(ErrorCode.NOT_FOUND, f"Scenario {scenario_id!r} was not found.",
                      f"Known scenarios for the {reading} reading: {known}.")


def _config(objective: float | None) -> PlatformConfig:
    if objective is None:
        return CONFIG
    return replace(CONFIG, default_objective=Objective(objective, CONFIG.default_objective.window_days))


@lru_cache(maxsize=128)
def _indicator(reading: Reading, scenario_id: str, objective: float | None) -> dict:
    s = _scenario(reading, scenario_id)
    cfg = _config(objective)
    edge = cfg.edge_service
    req = compute_sli(s.requests, edge, s.window, cfg)
    met = compute_sli_from_metrics(s.metrics, edge, s.window, cfg)
    burn = burn_ladder(s.requests, edge, s.window, cfg)
    return {
        "scenario": {"id": s.id, "title": s.title, "reading": reading,
                     "window": {"start": s.window.start.isoformat(), "end": s.window.end.isoformat()},
                     "errata": s.errata},
        "service": edge,
        "objective": burn.objective,
        "window_days": cfg.objective_for(edge).window_days,
        "page": bool(burn.firing_tiers),
        "requests": _sli(req),
        "metrics": {**_sli(met), "agrees": (met.total, met.good) == (req.total, req.good)},
        "burn": _burn(burn, cfg),
    }


def _sli(r: SliResult) -> dict:
    return {
        "source": r.source,
        "total": r.total,
        "good": r.good,
        "errors": r.total - r.good,
        "sli": r.sli,
        "user_error_rate": 1 - r.sli,
        "raw_error_rate": r.raw_error_rate,
        "exclusions": [{"rule": e.rule, "removed": e.removed,
                        "error_rate_without_rule": 1 - e.sli_without_rule,
                        "explanation": e.explanation} for e in r.exclusions],
    }


def _burn(b: BurnResult, cfg: PlatformConfig) -> dict:
    return {
        "single_window": b.single_window_burn,
        "firing_tiers": b.firing_tiers,
        "tiers": [{"tier": t.tier, "long_window_minutes": t.long_window_minutes,
                   "short_window_minutes": t.short_window_minutes, "threshold": t.threshold,
                   "long_burn": t.long_burn, "short_burn": t.short_burn, "firing": t.firing}
                  for t in b.tiers],
        "budget_consumed": b.budget_consumed,
        "budget_remaining": b.budget_remaining,
        "assumption": cfg.burn_assumption,
        "notes": b.assumptions,
    }


# ---------- endpoints ----------

ObjectiveParam = Query(None, gt=0, lt=1, description="Override the objective, e.g. 0.99")
ReadingParam = Query("corrected", description="Fixture reading: corrected (Section 17) or part1")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/services")
def services() -> list[dict]:
    return [{"id": s.id, "owner": s.owner, "on_edge_path": s.on_edge_path} for s in CONFIG.services]


@app.get("/slo")
def slo() -> dict:
    o = CONFIG.default_objective
    return {
        "edge_service": CONFIG.edge_service,
        "objective": o.objective,
        "window_days": o.window_days,
        "exclusions": CONFIG.exclusions,
        "burn_ladder": [{"tier": t.tier, "long_window_minutes": t.long_window_minutes,
                         "short_window_minutes": t.short_window_minutes, "threshold": t.threshold}
                        for t in CONFIG.burn_ladder],
        "long_window_assumption": CONFIG.burn_assumption,
    }


@app.get("/scenarios")
def scenarios(reading: Reading = ReadingParam, objective: float | None = ObjectiveParam) -> list[dict]:
    """Every scenario with its headline R1 result, for the sidebar."""
    out = []
    for entry in _index(reading):
        r = _indicator(reading, str(entry["id"]), objective)
        out.append({"id": r["scenario"]["id"], "title": r["scenario"]["title"], "page": r["page"],
                    "user_error_rate": r["requests"]["user_error_rate"],
                    "burn": r["burn"]["single_window"]})
    return out


@app.get("/scenarios/{scenario_id}/indicator")
def indicator(scenario_id: str, reading: Reading = ReadingParam,
              objective: float | None = ObjectiveParam) -> dict:
    """R1 for one scenario: indicator from both paths, exclusions, burn ladder, budget."""
    return _indicator(reading, scenario_id, objective)


# ---------- incident view: R2 cause, R4 plan, safety verdicts ----------

def _jsonable(obj: Any) -> Any:
    """Dataclasses, enums and datetimes to plain JSON values."""
    if is_dataclass(obj):
        return _jsonable(asdict(obj))
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


@lru_cache(maxsize=64)
def _attribution(reading: Reading, scenario_id: str):
    s = _scenario(reading, scenario_id)
    return rank_candidates(s.metrics, s.logs, s.spans, s.revisions, CONFIG, decision_time(s), reading)


@lru_cache(maxsize=64)
def _impact(reading: Reading, scenario_id: str, objective: float | None = None):
    """Blast radius and severity. Severity uses the same objective as the indicator, so changing the
    objective in the lab cannot make the indicator and the severity disagree."""
    s = _scenario(reading, scenario_id)
    cfg = _config(objective)
    radius = blast_radius(s.requests, s.metrics, s.logs, s.spans, s.context, s.window, cfg, reading)
    burn = burn_ladder(s.requests, cfg.edge_service, s.window, cfg)
    level, reason = severity(burn, radius, _attribution(reading, scenario_id)[0])
    return radius, level, reason


@app.get("/scenarios/{scenario_id}/incident")
def incident(scenario_id: str, reading: Reading = ReadingParam,
             autonomy: int | None = Query(None, ge=0, le=3, description="Autonomy level L0-L3"),
             approved_by: str | None = Query(None, min_length=1, max_length=64,
                                             description="Named human approving every proposed action"),
             ai_adapter: Literal["llm", "rules", "fault"] | None = Query(None, description="AI source override"),
             ai_fault: str | None = Query(None, max_length=16, description="Fault id for the fault adapter"),
             objective: float | None = ObjectiveParam) -> dict:
    """R2 + R3 + R4: the attributed cause with its evidence, the blast radius and severity, the
    recovery plan, and the safety-chain verdict for each action. Approval here is a what-if: it is
    not stored yet."""
    s = _scenario(reading, scenario_id)
    ranked = _attribution(reading, scenario_id)
    cause = ranked[0]
    rev = revision_for(s, cause)
    radius, level, reason = _impact(reading, scenario_id, objective)
    plan = plan_ladder(f"INC-{s.id}", cause, radius, CONFIG)
    from app.api.ai import review
    ai_review = review(reading, scenario_id, ai_adapter, ai_fault)
    from app.api.agent import effective_autonomy
    ctx = safety_context(s, rev, CONFIG, effective_autonomy(autonomy), approved_by, ai_review)
    actions = []
    for action in plan.actions:
        verdict = safety_chain(action, ctx, CONFIG)
        actions.append({**_jsonable(action), "decision": verdict.decision.value,
                        "reason": blocking_reason(verdict), "guards": _jsonable(verdict.results)})
    return {
        "scenario": {"id": s.id, "title": s.title, "reading": reading},
        "decision_time": ctx.now.isoformat(),
        "autonomy": ctx.autonomy.value,
        "approved_by": approved_by,
        "objective": _config(objective).default_objective.objective,
        "severity": level.value,
        "severity_reason": reason,
        "blast_radius": _jsonable(radius),
        "attribution": _jsonable(cause),
        "change": _jsonable(rev) if rev else None,
        "other_candidates": len(ranked) - 1,
        "plan": {"id": plan.id, "considered": plan.considered, "actions": actions},
        "ai_review": {k: ai_review.get(k) for k in ("status", "source", "model", "intent", "corrected_by")},
    }


@app.get("/scenarios/{scenario_id}/records/{record_id}")
def record(scenario_id: str, record_id: str, reading: Reading = ReadingParam) -> dict:
    """Open one evidence record (metric series, log line, trace span or revision) by exact id."""
    s = _scenario(reading, scenario_id)
    for kind, items in (("metric", s.metrics), ("log", s.logs), ("span", s.spans), ("revision", s.revisions)):
        for item in items:
            if item.id == record_id:
                return {"kind": kind, "record": _jsonable(item)}
    raise DomainError(ErrorCode.NOT_FOUND, f"Record {record_id!r} was not found in scenario {scenario_id}.",
                      "Use an id from the evidence list; ids are never matched approximately.")


# R5 + R6 routes (imported last: they reuse the caches above)
from app.api import agent, ai, custom, incidents, operator, summary  # noqa: E402

app.include_router(incidents.router)
app.include_router(summary.router)
app.include_router(ai.router)
app.include_router(agent.router)
app.include_router(operator.router)
app.include_router(custom.router)
