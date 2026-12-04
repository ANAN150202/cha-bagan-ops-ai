"""Load scenario fixtures (Appendix A format) into core records.

This is the boundary where outside data is checked and translated. It accepts:
- the compact form: request_observations = {"columns": [...], "rows": [[...], ...]}
- the verbose form: request_observations = [{...}, ...]

Rules from Appendix A:
- request ids are derived: REQ- plus the 1-based row number, zero-padded to 5 digits
- in the compact form, timestamp is whole seconds after window.start
All timestamps come out timezone-aware in UTC. A missing required field raises
FixtureError naming the file, section, record and field; nothing is guessed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.model.incident import Window
from core.model.records import (
    ConfigRevision,
    LogLine,
    MetricSample,
    RequestObservation,
    TraceSpan,
)

LOG_FIELDS = {"id", "timestamp", "service", "level", "message", "trace_id"}

REQUEST_COLUMNS = ["timestamp", "route", "service", "outcome",
                   "attempt_number", "is_canary", "mesh_rejected"]


class FixtureError(ValueError):
    pass


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    window: Window
    requests: list[RequestObservation]
    metrics: list[MetricSample]
    logs: list[LogLine]
    spans: list[TraceSpan]
    revisions: list[ConfigRevision]
    # Scenario facts: services, edge_path, declared_emergency_pattern, and per scenario
    # active_canary_routes, retry_policy, pods, human_principals, controllers, remediation_attempt
    context: dict[str, Any] = field(default_factory=dict)
    reading: str = "part1"  # "part1" or "corrected" (Section 17)
    errata: Any = None  # notes where Section 17 corrects this file
    source_file: str = ""

    def controllers(self) -> list[dict[str, Any]]:
        return list(self.context.get("controllers", []))


# ---------- Public functions ----------

def load_index(fixtures_dir: str | Path) -> list[dict[str, Any]]:
    """Return the scenario list from index.json, or one entry per scenario file if there is none."""
    folder = Path(fixtures_dir)
    index_file = folder / "index.json"
    if index_file.exists():
        data = _read_json(index_file)
        entries = data.get("scenarios", data) if isinstance(data, dict) else data
        if not isinstance(entries, list):
            raise FixtureError(f"{index_file}: expected a list of scenarios")
        return entries
    return [{"id": _scenario_id_from_name(p.name), "file": p.name}
            for p in sorted(folder.glob("scenario-*.json"))]


def load_scenario(path: str | Path) -> Scenario:
    path = Path(path)
    data = _read_json(path)
    where = path.name

    window_raw = _require(data, "window", where)
    window = Window(
        start=_parse_time(_require(window_raw, "start", f"{where} window"), None, where),
        end=_parse_time(_require(window_raw, "end", f"{where} window"), None, where),
    )
    if window.end <= window.start:
        raise FixtureError(f"{where}: window.end must be after window.start")

    scenario_meta = data.get("scenario")
    if isinstance(scenario_meta, dict):  # {"id": ..., "title": ...}
        scenario_id, title = scenario_meta.get("id"), scenario_meta.get("title")
    else:  # organizer files: "scenario": "A", "title": "..."
        scenario_id, title = scenario_meta, data.get("title")
    context = data.get("context") or {}
    if not isinstance(context, dict):
        raise FixtureError(f"{where}: context must be an object")
    return Scenario(
        id=str(scenario_id or _scenario_id_from_name(path.name)),
        title=str(title or ""),
        window=window,
        requests=_load_requests(data.get("request_observations", []), window, where),
        metrics=[_metric(r, i, window, where) for i, r in enumerate(data.get("metric_series", []), 1)],
        logs=[_log(r, i, window, where) for i, r in enumerate(data.get("log_lines", []), 1)],
        spans=[_span(r, i, where) for i, r in enumerate(data.get("trace_spans", []), 1)],
        revisions=[_revision(r, i, window, where) for i, r in enumerate(data.get("config_revisions", []), 1)],
        context=context,
        reading=str(data.get("reading") or "part1"),
        errata=data.get("errata") or data.get("corrections"),
        source_file=str(path),
    )


def load_scenario_by_id(fixtures_dir: str | Path, scenario_id: str) -> Scenario:
    """Find a scenario by exact id. An unknown id is an error, never a near match."""
    for entry in load_index(fixtures_dir):
        if str(entry.get("id")) == scenario_id:
            return load_scenario(Path(fixtures_dir) / entry["file"])
    raise FixtureError(f"Unknown scenario id {scenario_id!r} in {fixtures_dir}")


# ---------- Requests ----------

def _load_requests(section: Any, window: Window, where: str) -> list[RequestObservation]:
    if isinstance(section, dict):  # compact form
        columns = _require(section, "columns", f"{where} request_observations")
        missing = [c for c in REQUEST_COLUMNS if c not in columns]
        if missing:
            raise FixtureError(f"{where}: request_observations is missing columns {missing}")
        rows = section.get("rows", [])
        records = []
        for n, row in enumerate(rows, 1):
            if len(row) != len(columns):
                raise FixtureError(f"{where}: request row {n} has {len(row)} values, expected {len(columns)}")
            records.append(dict(zip(columns, row)))
    elif isinstance(section, list):  # verbose form
        records = section
    else:
        raise FixtureError(f"{where}: request_observations must be an object or a list")

    out = []
    for n, rec in enumerate(records, 1):
        ctx = f"{where} request {n}"
        for col in REQUEST_COLUMNS:
            _require(rec, col, ctx)
        out.append(RequestObservation(
            id=str(rec.get("id") or f"REQ-{n:05d}"),
            timestamp=_parse_time(rec["timestamp"], window, ctx),
            route=str(rec["route"]),
            service=str(rec["service"]),
            outcome=str(rec["outcome"]),
            attempt_number=int(rec["attempt_number"]),
            is_canary=bool(rec["is_canary"]),
            mesh_rejected=bool(rec["mesh_rejected"]),
            latency_ms=_opt_int(rec.get("latency_ms")),
            status_code=_opt_int(rec.get("status_code")),
            response_flags=rec.get("response_flags"),
        ))
    return out


# ---------- Other records ----------

def _metric(r: dict, i: int, window: Window, where: str) -> MetricSample:
    ctx = f"{where} metric {i}"
    return MetricSample(
        id=str(r.get("id") or f"MET-{i:03d}"),
        name=str(_require(r, "name", ctx)),
        labels={str(k): str(v) for k, v in (r.get("labels") or {}).items()},
        window_start=_parse_time(r["window_start"], window, ctx) if "window_start" in r else window.start,
        window_end=_parse_time(r["window_end"], window, ctx) if "window_end" in r else window.end,
        value=float(_require(r, "value", ctx)),
    )


def _log(r: dict, i: int, window: Window, where: str) -> LogLine:
    ctx = f"{where} log {i}"
    return LogLine(
        id=str(r.get("id") or f"LOG-{i:03d}"),
        timestamp=_parse_time(_require(r, "timestamp", ctx), window, ctx),
        service=str(_require(r, "service", ctx)),
        level=str(r.get("level", "")),
        message=str(_require(r, "message", ctx)),
        trace_id=r.get("trace_id"),
        attributes={k: v for k, v in r.items() if k not in LOG_FIELDS},
    )


def _span(r: dict, i: int, where: str) -> TraceSpan:
    ctx = f"{where} span {i}"
    return TraceSpan(
        id=str(r.get("id") or f"SPAN-{i:03d}"),
        trace_id=str(_require(r, "trace_id", ctx)),
        span_id=str(_require(r, "span_id", ctx)),
        parent_span_id=r.get("parent_span_id"),
        service=str(_require(r, "service", ctx)),
        span_kind=str(_require(r, "span_kind", ctx)),
        status_code=r.get("status_code"),
        attributes=dict(r.get("attributes") or {}),
    )


def _revision(r: dict, i: int, window: Window, where: str) -> ConfigRevision:
    ctx = f"{where} revision {i}"
    required = ["repository", "path", "object_kind", "object_name", "field",
                "previous_value", "current_value", "commit_sha", "author", "committed_at", "message"]
    for key in required:
        _require(r, key, ctx)
    return ConfigRevision(
        id=str(r.get("id") or f"CFG-{i:03d}"),
        repository=str(r["repository"]),
        path=str(r["path"]),
        object_kind=str(r["object_kind"]),
        object_name=str(r["object_name"]),
        field=str(r["field"]),
        previous_value=str(r["previous_value"]),
        current_value=str(r["current_value"]),
        commit_sha=str(r["commit_sha"]),
        author=str(r["author"]),
        committed_at=_parse_time(r["committed_at"], window, ctx),
        message=str(r["message"]),
        is_emergency=bool(r.get("is_emergency", False)),
        merged_at=_parse_time(r["merged_at"], window, ctx) if r.get("merged_at") else None,
        synced_at=_parse_time(r["synced_at"], window, ctx) if r.get("synced_at") else None,
        source=str(r.get("source", "git")),
    )


# ---------- Helpers ----------

def _read_json(path: Path) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise FixtureError(f"Fixture file not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise FixtureError(f"{path.name}: invalid JSON at line {exc.lineno}: {exc.msg}") from None


def _require(obj: Any, key: str, ctx: str) -> Any:
    if not isinstance(obj, dict) or key not in obj or obj[key] is None:
        raise FixtureError(f"{ctx}: missing required field {key!r}")
    return obj[key]


def _parse_time(value: Any, window: Window | None, ctx: str) -> datetime:
    """Seconds after window.start (int or float), or an ISO 8601 string with an offset."""
    if isinstance(value, bool):
        raise FixtureError(f"{ctx}: timestamp must be a number or ISO string, got {value!r}")
    if isinstance(value, (int, float)):
        if window is None:
            raise FixtureError(f"{ctx}: offset timestamp {value} needs a window start")
        return window.start + timedelta(seconds=value)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise FixtureError(f"{ctx}: bad timestamp {value!r}") from None
        if parsed.tzinfo is None:
            raise FixtureError(f"{ctx}: timestamp {value!r} has no UTC offset")
        return parsed.astimezone(timezone.utc)
    raise FixtureError(f"{ctx}: timestamp must be a number or ISO string, got {value!r}")


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _scenario_id_from_name(name: str) -> str:
    # "scenario-A.compact.json" -> "A"
    stem = name.split(".")[0]
    return stem.split("-", 1)[1] if "-" in stem else stem
