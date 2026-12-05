"""R5 + R6 endpoints: start a run for a scenario, execute plan actions, verify, close,
and read the incident with its full history.

The history lives in SQLite (data/ops.sqlite3) and never reads telemetry, so it stays
readable when the monitored service is down. A new run never deletes an older one.

Owner: Adil.
"""

from __future__ import annotations

import os
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from adapters.remediation.simulated_cluster import SimulatedCluster
from adapters.store.sqlite_store import SqliteStore
from adapters.telemetry.safety_inputs import revision_for, safety_context
from app.settings import ROOT, load_config
from core.analysis.api import burn_ladder, compute_sli
from core.lifecycle.service import Case, IncidentService
from core.model.errors import DomainError, ErrorCode
from core.safety.api import plan_ladder

Reading = Literal["corrected", "part1"]
CONFIG = load_config()
STORE = SqliteStore(os.environ.get("OPS_DB") or ROOT / "data" / "ops.sqlite3")
SERVICE = IncidentService(STORE, CONFIG, lambda: datetime.now(timezone.utc))
_CASES: dict[str, Case] = {}
_LOCK = threading.RLock()  # one command at a time: a double click cannot apply a fix twice

router = APIRouter()


class ActBody(BaseModel):
    actor: str = Field("on-call", min_length=1, max_length=64)
    approved_by: str | None = Field(None, min_length=1, max_length=64)
    idempotency_key: str | None = Field(None, min_length=1, max_length=200)


class CloseBody(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    note: str = Field("", max_length=500)


def _build(reading: Reading, scenario_id: str) -> Case:
    from app.api.main import _attribution, _impact, _scenario  # shared caches

    s = _scenario(reading, scenario_id)
    cause = _attribution(reading, scenario_id)[0]
    radius, level, reason = _impact(reading, scenario_id)
    rev = revision_for(s, cause)
    plan = plan_ladder(f"INC-{s.id}", cause, radius, CONFIG)
    sli = compute_sli(s.requests, CONFIG.edge_service, s.window, CONFIG)
    burn = burn_ladder(s.requests, CONFIG.edge_service, s.window, CONFIG)

    live, broken, heal = {}, {}, {}
    if not cause.declined:
        target = f"{cause.object_kind}/{cause.object_name}"
        setting = f"{target} {cause.field}"
        live[setting] = str(cause.current_value)
        broken[setting] = {str(cause.current_value)}
        attempt = s.context.get("remediation_attempt")
        if isinstance(attempt, dict) and attempt.get("applied_value") is not None:
            broken[setting].add(str(attempt["applied_value"]))  # the earlier fix did not help
        for c in s.controllers():
            if c.get("self_heal"):
                heal[target] = f"{c.get('name')} (app {c.get('app')})"
    residual = radius.user_visible_error_rate if (radius.subset or radius.pod) else 0.0
    cluster = SimulatedCluster(live, broken, heal, 1 - sli.sli, residual)

    def safety(approved_by, extra):
        from app.api.ai import review
        from app.api.agent import controls, effective_autonomy
        ctx = safety_context(s, rev, CONFIG, effective_autonomy(controls()["autonomy"]), approved_by, review(reading, scenario_id))
        return replace(ctx, prior_attempts=tuple(ctx.prior_attempts) + tuple(extra))

    attempt = s.context.get("remediation_attempt")
    return Case(scenario_id=s.id, reading=reading, title=s.title, attribution=cause, radius=radius,
                severity=level, severity_reason=reason, plan=plan, before_rate=1 - sli.sli,
                burn=burn.single_window_burn, objective=burn.objective, budget_consumed=burn.budget_consumed,
                safety=safety, cluster=cluster, prior_attempt=attempt if isinstance(attempt, dict) else None,
                live=live)


def _case(incident_id: str) -> Case:
    if incident_id in _CASES:
        return _CASES[incident_id]
    rec = STORE.get_record(incident_id)
    if rec is None:
        raise DomainError(ErrorCode.NOT_FOUND, f"Incident {incident_id!r} was not found.",
                          "Start a run for the scenario first.")
    case = _build(rec["reading"], rec["scenario_id"])
    case.cluster.live.update(rec.get("live") or {})  # pick up where it was before a restart
    _CASES[incident_id] = case
    return case


def _incident_id(reading: str, scenario_id: str, run: int) -> str:
    return f"INC-{scenario_id}{'' if reading == 'corrected' else '-P1'}-{run}"


def _runs(reading: str, scenario_id: str) -> list[dict]:
    prefix = _incident_id(reading, scenario_id, 0)[:-1]
    return [r for r in STORE.list_records() if r["id"].startswith(prefix) and r["id"][len(prefix):].isdigit()]


@router.post("/scenarios/{scenario_id}/runs")
def start_run(scenario_id: str, reading: Reading = Query("corrected"),
              new: bool = Query(False, description="Start a fresh run; older runs and their history are kept")) -> dict:
    """Open the latest run for this scenario, or a new one. The pipeline records detection,
    attribution, severity and the plan in the history."""
    with _LOCK:
        runs = _runs(reading, scenario_id)
        n = max((int(r["id"].rsplit("-", 1)[1]) for r in runs), default=0)
        if n == 0 or new:
            n += 1
        incident_id = _incident_id(reading, scenario_id, n)
        if STORE.get_record(incident_id) is None:
            _CASES[incident_id] = _build(reading, scenario_id)
        return {**SERVICE.open(_case(incident_id), incident_id), "plan": _plan(_case(incident_id))}


def _plan(case: Case) -> list[dict]:
    return [{"id": a.id, "action": a.action, "target": a.target, "ladder_level": a.ladder_level.value,
             "params": a.params} for a in case.plan.actions]


@router.get("/incidents")
def list_incidents() -> list[dict]:
    """Every run so far, newest last. Served from the audit store only."""
    return [{k: r[k] for k in ("id", "scenario_id", "reading", "title", "status", "severity", "opened_at")}
            for r in STORE.list_records()]


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict:
    """The incident and its full, append-only history."""
    return SERVICE.state(incident_id)


@router.post("/incidents/{incident_id}/actions/{action_id}/execute")
def execute(incident_id: str, action_id: str, body: ActBody) -> dict:
    """Run one plan action through the safety chain and, if allowed, apply it once."""
    with _LOCK:
        return SERVICE.execute(_case(incident_id), incident_id, action_id, body.actor, body.approved_by,
                               body.idempotency_key, allowance=hourly_allowance)


def actions_last_hour() -> dict:
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    return {"last_hour": STORE.count_since("action_executed", since), "limit": CONFIG.agent_budget.max_actions_per_hour}


def hourly_allowance(action: str) -> str | None:
    """None while the hourly action budget has room, otherwise why the action is refused."""
    a = actions_last_hour()
    if a["last_hour"] < a["limit"]:
        return None
    return (f"hourly action budget used up: {a['last_hour']} of {a['limit']} actions executed in the last hour; "
            f"{action} is refused until the hour rolls over (limit in config/platform.toml, max_actions_per_hour)")


class ResumeBody(BaseModel):
    actor: str = Field(..., min_length=1, max_length=64)
    role: str = Field("sre-on-call", max_length=40)
    note: str = Field("", max_length=300)


@router.post("/incidents/{incident_id}/resume")
def resume(incident_id: str, body: ResumeBody) -> dict:
    """A person takes ownership of an escalated incident; it returns to planning (Section 9)."""
    with _LOCK:
        return SERVICE.resume(incident_id, f"{body.actor}", body.note or f"as {body.role}")


@router.post("/incidents/{incident_id}/verification")
def verify(incident_id: str, body: ActBody) -> dict:
    """Re-read the indicator after the fix: recovered, or back to planning."""
    with _LOCK:
        return SERVICE.verify(_case(incident_id), incident_id, body.actor)


@router.post("/incidents/{incident_id}/close")
def close(incident_id: str, body: CloseBody) -> dict:
    """A human closes the incident; refused (and recorded) without a recovered verification."""
    with _LOCK:
        return SERVICE.close(_case(incident_id), incident_id, body.actor, body.note)
