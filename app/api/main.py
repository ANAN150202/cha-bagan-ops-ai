"""FastAPI app: endpoints from Section 11, health and readiness, scenario replay.

Run from the repo root:
    python -m uvicorn app.api.main:app --reload --port 8000

So far: service directory, objectives, scenario list and the R1 indicator per scenario.

Owner: Adil.
"""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from typing import Literal

from fastapi import FastAPI, Query

from adapters.telemetry.fixture_loader import Scenario, load_index, load_scenario
from app.api import errors
from app.settings import ROOT, load_config
from core.analysis.api import burn_ladder, compute_sli, compute_sli_from_metrics
from core.model.config import Objective, PlatformConfig
from core.model.errors import DomainError, ErrorCode
from core.model.incident import BurnResult, SliResult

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
