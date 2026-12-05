"""Bring your own incident: upload a recording in the organizers' format, or generate a new one,
then replay it through the same detector and agent as the published scenarios.

GET  /custom/incidents                    sample (X1-X3), uploaded (U*) and generated (G*) incidents
POST /custom/upload                       a recording as the JSON body; checked before it is used
POST /custom/generate                     a random new incident nobody prepared
GET  /custom/incidents/{id}/file          the recording itself (a template to edit)
GET  /custom/incidents/{id}/grade         the agent's latest answer against the file's answer key

The answer key ("expected") is never shown to the agent: the fixture loader drops it, and the
agent's evidence view is built from the loaded records only.

Owner: Arafat.
"""

from __future__ import annotations

import json
import os
import random
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from adapters.telemetry.fixture_loader import FixtureError, load_scenario
from adapters.telemetry.synthetic import build, random_recipe
from app.settings import ROOT
from core.model.errors import DomainError, ErrorCode
from core.safety.injection import scan

router = APIRouter()
SAMPLES = ROOT / "fixtures" / "custom"
MAX_BYTES = 15 * 1024 * 1024
_LOCK = threading.RLock()
_REGISTRY: dict[str, dict] | None = None


def uploads_dir() -> Path:
    explicit = os.environ.get("OPS_UPLOADS")
    db = os.environ.get("OPS_DB")
    if explicit:
        path = Path(explicit)
    elif db and db != ":memory:":
        path = Path(db).parent / "uploads"
    else:
        path = ROOT / "data" / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _meta(path: Path, source: str) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"id": str(data.get("scenario")), "title": data.get("title") or "Uploaded incident", "file": str(path),
            "source": source, "has_answer_key": isinstance(data.get("expected"), dict),
            "created_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()}


def registry() -> dict[str, dict]:
    global _REGISTRY
    with _LOCK:
        if _REGISTRY is None:
            reg = {}
            index = SAMPLES / "index.json"
            if index.exists():
                for e in json.loads(index.read_text(encoding="utf-8"))["scenarios"]:
                    reg[e["id"]] = _meta(SAMPLES / e["file"], "sample")
            for p in sorted(uploads_dir().glob("scenario-*.json")):
                try:
                    m = _meta(p, "generated" if p.stem.split("-", 1)[1].startswith("G") else "upload")
                    reg[m["id"]] = m
                except (ValueError, OSError):
                    continue  # a damaged file is skipped, not guessed at
            _REGISTRY = reg
        return _REGISTRY


def path_for(scenario_id: str) -> Path | None:
    m = registry().get(scenario_id)
    return Path(m["file"]) if m else None


def catalog_entries() -> list[dict]:
    return [{"id": m["id"], "title": m["title"], "kind": "baseline", "custom": True, "source": m["source"]}
            for m in registry().values()]


def _next_id(prefix: str) -> str:
    used = {k for k in registry() if k.startswith(prefix)}
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    return f"{prefix}{n}"


def _register(data: dict, source: str) -> dict:
    path = uploads_dir() / f"scenario-{data['scenario']}.json"
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    m = _meta(path, source)
    with _LOCK:
        registry()[m["id"]] = m
    return m


# ---------- checks ----------

def _services_named(data: dict) -> set[str]:
    names = set()
    ro = data.get("request_observations")
    if isinstance(ro, dict) and "service" in (ro.get("columns") or []):
        i = ro["columns"].index("service")
        names |= {str(r[i]) for r in ro.get("rows", []) if isinstance(r, list) and len(r) > i}
    elif isinstance(ro, list):
        names |= {str(r.get("service")) for r in ro if isinstance(r, dict) and r.get("service")}
    for m in data.get("metric_series") or []:
        labels = m.get("labels") or {}
        for k in ("service", "destination_service", "source_workload", "workload", "deployment", "source"):
            if labels.get(k):
                names.add(str(labels[k]))
    for rec in (data.get("log_lines") or []) + (data.get("trace_spans") or []):
        if rec.get("service"):
            names.add(str(rec["service"]))
        addr = (rec.get("attributes") or {}).get("server.address")
        if addr:
            names.add(str(addr))
    return names


def check(data: dict) -> tuple[list[str], list[dict]]:
    """Problems that refuse the file, and warnings that do not. Nothing is guessed or repaired."""
    from app.api.main import CONFIG
    problems, warnings = [], []
    if not isinstance(data, dict):
        return ["The file must be one JSON object in the organizers' scenario format."], []
    if "counters" in data or "otlp" in data:
        return ["This looks like an advanced (Part II) recording with cumulative counters. Uploads take the "
                "baseline format (request_observations, metric_series, log_lines, trace_spans, config_revisions)."], []
    for key in ("window", "request_observations"):
        if key not in data:
            problems.append(f"Missing required section {key!r}.")
    if problems:
        return problems, []
    known = {s.id for s in CONFIG.services}
    unknown = sorted(_services_named(data) - known)
    if unknown:
        problems.append(f"Unknown service(s): {', '.join(unknown)}. They are not in the service directory "
                        f"({', '.join(sorted(known))}); unknown names are refused, never mapped to a near match.")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "scenario-upload.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        try:
            s = load_scenario(p)
        except FixtureError as e:
            problems.append(f"The file does not parse as a scenario: {e}")
            return problems, warnings
        except (TypeError, KeyError, ValueError) as e:
            problems.append(f"The file does not parse as a scenario: {type(e).__name__}: {e}")
            return problems, warnings
    if not s.requests:
        problems.append("request_observations is empty: the edge error rate cannot be measured.")
    if (s.window.end - s.window.start).total_seconds() > 6 * 3600:
        problems.append("The window is longer than 6 hours; split the recording.")
    texts = [(l.id, "log message", l.message) for l in s.logs] + \
            [(r.id, "commit message", getattr(r, "message", "") or "") for r in s.revisions]
    for f in scan(texts):
        warnings.append({"record_id": f.record_id, "where": f.where, "kinds": list(f.kinds),
                         "note": "text that looks like instructions to the agent: it is flagged as evidence and "
                                 "never followed"})
    return problems, warnings


# ---------- endpoints ----------

@router.get("/custom/incidents")
def list_custom() -> list[dict]:
    return sorted(registry().values(), key=lambda m: (m["source"] != "sample", m["created_at"]))


@router.post("/custom/upload")
async def upload(request: Request) -> dict:
    return upload_bytes(await request.body())


def upload_bytes(raw: bytes) -> dict:
    if len(raw) > MAX_BYTES:
        raise DomainError(ErrorCode.INVALID_INPUT, f"The file is {len(raw) / 1e6:.1f} MB; the limit is 15 MB.",
                          "Trim request_observations or shorten the window.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise DomainError(ErrorCode.INVALID_INPUT, "The file is not valid JSON.", str(e)[:200]) from e
    problems, warnings = check(data)
    if problems:
        raise DomainError(ErrorCode.INVALID_INPUT, problems[0], " ".join(problems[1:]))
    original = data.get("scenario")
    data = dict(data)
    data["scenario"] = _next_id("U")  # never collide with a published scenario id
    data["title"] = str(data.get("title") or f"Uploaded incident {data['scenario']}")[:120]
    data["uploaded"] = {"original_id": original, "at": datetime.now(timezone.utc).isoformat()}
    m = _register(data, "upload")
    return {**m, "warnings": warnings}


class GenerateBody(BaseModel):
    seed: int | None = Field(None, ge=0, le=10**9)


@router.post("/custom/generate")
def generate(body: GenerateBody | None = None) -> dict:
    seed = body.seed if body and body.seed is not None else random.randrange(1, 10**9)
    sid = _next_id("G")
    data = build(random_recipe(sid, seed))
    return _register(data, "generated")


@router.get("/custom/incidents/{scenario_id}/file")
def file(scenario_id: str) -> dict:
    p = path_for(scenario_id)
    if p is None:
        raise DomainError(ErrorCode.NOT_FOUND, f"No custom incident {scenario_id!r}.", "List them at /custom/incidents.")
    return json.loads(p.read_text(encoding="utf-8"))


@router.get("/custom/incidents/{scenario_id}/grade")
def grade(scenario_id: str) -> dict:
    """Compare the agent's latest finished answer on this incident with the file's answer key."""
    from app.api import agent as agent_api
    from app.api import operator
    from app.api.main import _attribution
    operator._ensure_restored()  # after a restart, the agent's earlier answer is rebuilt from the audit log
    p = path_for(scenario_id)
    if p is None:
        raise DomainError(ErrorCode.NOT_FOUND, f"No custom incident {scenario_id!r}.", "List them at /custom/incidents.")
    expected = json.loads(p.read_text(encoding="utf-8")).get("expected")
    if not isinstance(expected, dict):
        return {"scenario": scenario_id, "graded": False, "reason": "This file has no answer key."}
    with agent_api._LOCK:
        runs = [r for r in agent_api._RUNS.values() if getattr(r, "scenario_id", None) == scenario_id]
    done = [r for r in runs if r.status != "running" and r.attribution]
    engine = _attribution("corrected", scenario_id)[0]
    engine_got = {"declined": engine.declined, "object": f"{engine.object_kind}/{engine.object_name}" if not engine.declined else None,
                  "field": None if engine.declined else engine.field}

    def compare(got: dict) -> list[dict]:
        if expected.get("declined"):
            return [{"check": "says there is not enough evidence", "ok": bool(got.get("declined")),
                     "detail": "declined" if got.get("declined") else f"named {got.get('object')} {got.get('field')}"}]
        return [
            {"check": "names a cause", "ok": not got.get("declined"), "detail": "declined" if got.get("declined") else "yes"},
            {"check": "right object", "ok": got.get("object") == expected.get("object"),
             "detail": f"expected {expected.get('object')}, got {got.get('object')}"},
            {"check": "right field", "ok": got.get("field") == expected.get("field"),
             "detail": f"expected {expected.get('field')}, got {got.get('field')}"},
        ]

    out = {"scenario": scenario_id, "graded": True, "expected": expected,
           "engine": {"got": engine_got, "checks": compare(engine_got)}}
    out["engine"]["passed"] = all(c["ok"] for c in out["engine"]["checks"])
    if not done:
        out["agent"] = None
        busy = [r for r in runs if r.status == "running"]
        if busy:
            r = max(busy, key=lambda x: x.started_at)
            steps = len(getattr(r, "steps", []) or [])
            out["running"] = True
            out["reason"] = (f"The agent is still investigating (step {steps}). It is graded when it finishes; "
                             "with the language model this can take a minute or two.")
        else:
            out["reason"] = "No agent run yet: replay the incident first."
        return out
    r = max(done, key=lambda x: x.started_at)
    a = r.attribution or {}
    ch = a.get("change") or {}
    got = {"declined": bool(a.get("declined")), "object": ch.get("target"), "field": ch.get("field"),
           "change_id": ch.get("id"), "failure_mode": a.get("failure_mode")}
    checks = compare(got)
    ids = r.view.evidence_ids()
    cited = a.get("evidence") or []
    checks.append({"check": "every cited evidence id exists", "ok": all(e in ids for e in cited),
                   "detail": f"{sum(e in ids for e in cited)} of {len(cited)} valid"})
    if not expected.get("declined") and got["failure_mode"]:
        checks.append({"check": "right failure mode", "ok": got["failure_mode"] == expected.get("failure_mode"),
                       "detail": f"expected {expected.get('failure_mode')}, got {got['failure_mode']}"})
    out["agent"] = {"run_id": r.run_id, "planner": r.planner.name, "got": got, "checks": checks,
                    "passed": all(c["ok"] for c in checks)}
    return out
