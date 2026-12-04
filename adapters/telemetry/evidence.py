"""Anti-corruption layer: turn either fixture format into the agent's EvidenceView.

Baseline scenarios (A-H) come as flat records; the advanced ones (I-R) come as 72 hours of
1-minute cumulative counters, OTLP traces and logs, and change events from four sources (git,
gitops, k8s_audit, feature_flag). Both end up as the same flat, id-addressed evidence, so the
agent and its tools never see vendor formats.

For the advanced counters the view keeps, per series, the increase over the last 5 minutes and
the same 5 minutes one hour earlier (reset-aware, scrape gaps skipped), which is what an on-call
engineer would read first.

The "hint" is the deterministic rules' reading, used only by the rules planner (the fallback
when the model is unavailable). For the advanced format it attributes by mechanism, not by
recency: the dominant response flag picks the config family that can cause it, and a change
outside that family is ruled out however recent it is.

Owner: Arafat.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent.tools import EvidenceView

FLAG_MODE = {"UO": "pool_overflow", "UH": "host_ejection", "UF": "host_ejection", "UT": "deadline_exceeded",
             "URX": "retry_limit", "RL": "rate_limited", "UC": "pod_crash", "-": "upstream_error"}
MECHANISM = {
    "UO": ("connectionpool", "maxconnections", "maxpendingrequests", "http1maxpending", "pool"),
    "UH": ("outlierdetection", "consecutive", "ejection", "baseejectiontime"),
    "UF": ("outlierdetection", "consecutive", "ejection"),
    "UT": ("timeout", "perTryTimeout".lower()),
    "URX": ("retries", "retry", "attempts", "retryon"),
    "RL": ("ratelimit", "rate_limit", "local_ratelimit", "tokens_per_fill", "max_tokens"),
}


# ---------- baseline (A-H) ----------

def baseline_view(s, indicator: dict, hint: dict, failure_modes: list[str]) -> EvidenceView:
    """s is a loaded baseline Scenario; indicator is the R1 result; hint is the rules' reading."""
    now = _decision_time(s)
    changes = [{"id": r.id, "source": r.source or "git", "at": r.committed_at.isoformat(),
                "minutes_before": int((now - r.committed_at).total_seconds() // 60),
                "target": f"{r.object_kind}/{r.object_name}", "path": r.path, "field": r.field,
                "previous": r.previous_value, "current": r.current_value, "author": r.author,
                "commit": r.commit_sha, "message": r.message} for r in s.revisions]
    req = indicator["requests"]
    symptom = {"headline": _headline(indicator), "user_error_rate": round(req["user_error_rate"], 5),
               "raw_error_rate": round(req["raw_error_rate"], 5), "burn": round(indicator["burn"]["single_window"], 2),
               "objective": indicator["objective"], "page": indicator["page"], "failure_modes": failure_modes}
    return EvidenceView(
        scenario_id=s.id, title=s.title, source="baseline", decision_time=now.isoformat(),
        edge_service=indicator["service"], services=list(s.context.get("services", [])),
        metrics=[{"id": m.id, "name": m.name, "labels": m.labels, "value": m.value} for m in s.metrics],
        logs=[{"id": l.id, "service": l.service, "level": l.level, "message": l.message,
               "trace_id": l.trace_id, "attributes": l.attributes} for l in s.logs],
        spans=[{"id": p.id, "trace_id": p.trace_id, "span_id": p.span_id, "parent": p.parent_span_id,
                "service": p.service, "kind": p.span_kind, "status": p.status_code, "attributes": p.attributes}
               for p in s.spans],
        changes=changes, symptom=symptom, notes=list(s.errata or [])[:4], hint=hint)


def _decision_time(s) -> datetime:
    raw = s.context.get("decision_time")
    return datetime.fromisoformat(raw) if raw else s.window.end


def _headline(ind: dict) -> str:
    req = ind["requests"]
    return (f"{ind['service']}: {req['user_error_rate']:.2%} of user requests failing "
            f"(raw error rate {req['raw_error_rate']:.2%}), burn {ind['burn']['single_window']:.1f}x")


# ---------- advanced (I-R) ----------

def _increase(values: list, end: int, minutes: int) -> float | None:
    """Increase of a cumulative counter over [end-minutes, end], reset-aware; None if all gaps."""
    window = [v for v in values[max(0, end - minutes):end + 1] if v is not None]
    if len(window) < 2:
        return None
    total = 0.0
    for a, b in zip(window, window[1:]):
        total += b - a if b >= a else b  # a drop is a counter reset: count from zero
    return total


def _otlp_attrs(items: list) -> dict[str, Any]:
    out = {}
    for a in items or []:
        v = a.get("value", {})
        out[a["key"]] = next(iter(v.values()), None) if v else None
    return out


def _nano(ts: str | int | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(int(ts) / 1e9, tz=timezone.utc).isoformat()


def _duration(sp: dict) -> float | None:
    try:
        return round((int(sp["endTimeUnixNano"]) - int(sp["startTimeUnixNano"])) / 1e6, 1)
    except (KeyError, TypeError, ValueError):
        return None


def load_advanced(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def advanced_view(raw: dict, edge_service: str, objective: float, failure_modes: list[str],
                  end: int | None = None) -> EvidenceView:
    """end is the counter point the platform is deciding at (default: the last point)."""
    sid = str(raw["scenario"])
    points = raw["window"]["points"]
    end = points - 1 if end is None else end
    start = datetime.fromisoformat(raw["window"]["start"])
    now = start.timestamp() + end * raw["window"].get("step_seconds", 60)
    decided = datetime.fromtimestamp(now, tz=start.tzinfo)

    metrics = []
    for i, c in enumerate(raw.get("counters", []), 1):
        v = c["values"]
        if c.get("type") == "gauge":
            last = next((x for x in reversed(v[:end + 1]) if x is not None), None)
            value, earlier = last, (v[end - 60] if end >= 60 else None)
        else:
            value, earlier = _increase(v, end, 5), (_increase(v, end - 60, 5) if end >= 65 else None)
        gaps = sum(1 for x in v[max(0, end - 60):end + 1] if x is None)
        entry = {"id": f"CTR-{sid}{i:02d}", "name": c["name"], "labels": c.get("labels", {}),
                 "kind": c.get("type", "counter"), "value": value,
                 "same_5m_one_hour_earlier": earlier, "scrape_gaps_last_hour": gaps}
        if c.get("type") != "gauge":
            peak, at = 0.0, None
            for e in range(max(5, end - 1440), end + 1, 5):
                inc = _increase(v, e, 5) or 0.0
                if inc > peak:
                    peak, at = inc, e
            if at is not None:
                entry["peak_5m_last_24h"], entry["peak_minutes_ago"] = peak, end - at
        metrics.append(entry)

    spans, logs = [], []
    for rs in raw.get("otlp", {}).get("traces", {}).get("resourceSpans", []):
        service = _otlp_attrs(rs.get("resource", {}).get("attributes")).get("service.name", "unknown")
        for ss in rs.get("scopeSpans", []):
            for sp in ss.get("spans", []):
                attrs = _otlp_attrs(sp.get("attributes"))
                code = sp.get("status", {}).get("code", 0)
                spans.append({"id": f"SPN-{sid}-{sp['spanId'][:8]}", "trace_id": sp.get("traceId"),
                              "span_id": sp.get("spanId"), "parent": sp.get("parentSpanId") or None,
                              "service": service, "kind": {2: "SERVER", 3: "CLIENT"}.get(sp.get("kind"), str(sp.get("kind"))),
                              "name": sp.get("name"), "status": "ERROR" if code == 2 else "OK",
                              "at": _nano(sp.get("startTimeUnixNano")),
                              "duration_ms": _duration(sp), "attributes": attrs})
    n = 0
    for rl in raw.get("otlp", {}).get("logs", {}).get("resourceLogs", []):
        service = _otlp_attrs(rl.get("resource", {}).get("attributes")).get("service.name", "unknown")
        for sl in rl.get("scopeLogs", []):
            for rec in sl.get("logRecords", []):
                n += 1
                logs.append({"id": f"LOG-{sid}{n:02d}", "service": service, "level": rec.get("severityText", ""),
                             "message": (rec.get("body") or {}).get("stringValue", ""), "trace_id": rec.get("traceId"),
                             "at": _nano(rec.get("timeUnixNano")), "attributes": _otlp_attrs(rec.get("attributes"))})

    changes = []
    for i, ev in enumerate(raw.get("change_events", []), 1):
        at = datetime.fromisoformat(ev["at"])
        target = ev.get("path") or ev.get("resource") or ev.get("flag") or ev.get("app") or ""
        changes.append({"id": f"CHG-{sid}{i:02d}", "source": ev.get("source", "git"), "at": at.isoformat(),
                        "minutes_before": int((decided - at).total_seconds() // 60), "target": target,
                        "field": ev.get("field") or ev.get("verb") or ev.get("event") or "",
                        "previous": ev.get("previous"), "current": ev.get("current"),
                        "author": ev.get("author") or ev.get("actor") or ev.get("user") or ev.get("initiated_by"),
                        "merged_by": ev.get("merged_by"), "commit": ev.get("sha") or ev.get("revision"),
                        "message": ev.get("message", ""),
                        "detail": {k: v for k, v in ev.items() if k not in (
                            "source", "at", "path", "field", "previous", "current", "author", "message")}})
    changes = [c for c in changes if c["minutes_before"] >= 0]

    symptom = advanced_symptom(raw, edge_service, objective, end)
    symptom["failure_modes"] = failure_modes
    view = EvidenceView(scenario_id=sid, title=raw.get("title", sid), source="advanced",
                        decision_time=decided.isoformat(), edge_service=symptom["service"],
                        services=sorted({p["service"] for p in spans} | {symptom["service"]}),
                        metrics=metrics, logs=logs, spans=spans, changes=changes, symptom=symptom,
                        notes=[x for x in raw.get("notes", []) if "ground truth" not in x])
    view.hint = advanced_hint(view, symptom)
    return view


def _edge_series(raw: dict, edge_service: str) -> tuple[str, list[dict]]:
    series = [c for c in raw.get("counters", []) if c["name"] == "istio_requests_total"
              and c.get("labels", {}).get("reporter") == "destination"
              and not ({"pod", "route"} & set(c.get("labels", {})))]
    services = {c["labels"].get("destination_service") for c in series}
    service = edge_service if edge_service in services else ("payments-api" if "payments-api" in services
                                                             else next(iter(services), edge_service))
    return service, [c for c in series if c["labels"].get("destination_service") == service]


def advanced_symptom(raw: dict, edge_service: str, objective: float, end: int, minutes: int = 5) -> dict:
    """User-facing error rate at the edge over the last few minutes, from the counters."""
    service, series = _edge_series(raw, edge_service)
    total = errors = 0.0
    for c in series:
        inc = _increase(c["values"], end, minutes) or 0.0
        total += inc
        code = str(c["labels"].get("response_code", ""))
        if code.startswith("5") or code == "429":
            errors += inc
    rate = errors / total if total else 0.0
    burn = rate / (1 - objective) if objective < 1 else 0.0
    internal = 0.0  # failing calls inside the mesh (source reporter), even when retries hide them from users
    for c in raw.get("counters", []):
        lab = c.get("labels", {})
        code = str(lab.get("response_code", ""))
        if c["name"] == "istio_requests_total" and lab.get("reporter") == "source" and (code.startswith("5") or code == "429"):
            internal += _increase(c["values"], end, minutes) or 0.0
    internal_rate = internal / total if total else 0.0
    slow, slow_before, routes = latency(raw, service, end, minutes)
    latency_firing = slow >= 0.05 and slow >= 3 * max(slow_before, 0.001)
    headline = f"{service}: {rate:.2%} of requests failing over the last {minutes} min, burn {burn:.1f}x"
    if latency_firing:
        headline += f"; {slow:.1%} of requests slower than 300 ms (was {slow_before:.1%}) on {', '.join(routes)}"
    if internal_rate >= 0.01:
        headline += f"; {int(internal):,} calls failing inside the mesh ({internal_rate:.1%} of edge traffic)"
    return {"service": service, "headline": headline, "user_error_rate": round(rate, 5),
            "burn": round(burn, 2), "objective": objective, "page": burn >= 1.0 or latency_firing,
            "availability_firing": burn >= 1.0, "latency_firing": latency_firing,
            "slow_share": round(slow, 4), "slow_share_one_hour_earlier": round(slow_before, 4),
            "slow_routes": routes, "requests_last_window": int(total),
            "internal_error_rate": round(internal_rate, 5), "internal_failed_calls": int(internal)}


def latency(raw: dict, service: str, end: int, minutes: int = 5) -> tuple[float, float, list[str]]:
    """Share of requests slower than 300 ms now and one hour earlier, from the duration buckets."""
    buckets: dict[str, dict[str, list]] = {}
    for c in raw.get("counters", []):
        lab = c.get("labels", {})
        if c["name"] == "istio_request_duration_milliseconds_bucket" and lab.get("destination_service") == service:
            buckets.setdefault(lab.get("route", "all"), {})[lab.get("le")] = c["values"]
    now_slow = now_all = before_slow = before_all = 0.0
    routes = []
    for route, b in buckets.items():
        if "300" not in b or "+Inf" not in b:
            continue
        a_now, f_now = _increase(b["+Inf"], end, minutes) or 0, _increase(b["300"], end, minutes) or 0
        a_bef, f_bef = (_increase(b["+Inf"], end - 60, minutes) or 0), (_increase(b["300"], end - 60, minutes) or 0)
        now_all, now_slow = now_all + a_now, now_slow + (a_now - f_now)
        before_all, before_slow = before_all + a_bef, before_slow + (a_bef - f_bef)
        if a_now and (a_now - f_now) / a_now >= 0.05:
            routes.append(route)
    return (now_slow / now_all if now_all else 0.0), (before_slow / before_all if before_all else 0.0), routes


def advanced_hint(view: EvidenceView, symptom: dict) -> dict:
    """The rules' attribution for the advanced format: by mechanism, not recency."""
    if not view.spans and not view.logs:
        return {"change_id": None, "failure_mode": "unknown", "caller": "", "callee": "",
                "mechanism": "not enough evidence to attribute", "evidence": [m["id"] for m in view.metrics[:2]],
                "missing_evidence": ["trace spans (sampled out)", "log lines",
                                     "counter points during the change (scrape gap)" if any(
                                         m.get("scrape_gaps_last_hour") for m in view.metrics) else "change history around the onset"],
                "plan": {"action": "escalate", "target": symptom["service"],
                         "reason": "insufficient evidence: a person must investigate"}}
    # dominant failure flag on outgoing calls (source reporter), last 5 minutes
    flags: dict[tuple[str, str, str], float] = {}
    for m in view.metrics:
        lab = m["labels"]
        if m["name"] != "istio_requests_total" or lab.get("reporter") != "source":
            continue
        code = str(lab.get("response_code", ""))
        if (code.startswith("5") or code == "429") and (m["value"] or 0) > 0:
            key = (lab.get("source_workload", ""), lab.get("destination_service", ""), lab.get("response_flags", "-"))
            flags[key] = flags.get(key, 0) + (m["value"] or 0)
    peak_note = ""
    if not flags:  # quiet now: read the worst 5 minutes of the last day (a limit that binds only at peak)
        for m in view.metrics:
            lab = m["labels"]
            code = str(lab.get("response_code", ""))
            if (m["name"] == "istio_requests_total" and lab.get("reporter") == "source"
                    and (code.startswith("5") or code == "429") and (m.get("peak_5m_last_24h") or 0) > 0):
                key = (lab.get("source_workload", ""), lab.get("destination_service", ""), lab.get("response_flags", "-"))
                flags[key] = flags.get(key, 0) + m["peak_5m_last_24h"]
                peak_note = f" (at the daily peak, {m.get('peak_minutes_ago')} min ago)"
    if not flags:
        for p in view.spans:
            a = p["attributes"]
            code = str(a.get("http.status_code") or a.get("http.response.status_code") or "")
            if p["kind"] == "CLIENT" and code.startswith("5"):
                key = (p["service"], a.get("server.address", ""), a.get("response_flags", "-"))
                flags[key] = flags.get(key, 0) + 1
    if not flags and symptom.get("latency_firing"):
        slow = sorted((p for p in view.spans if p["kind"] == "CLIENT" and p.get("duration_ms")),
                      key=lambda p: -p["duration_ms"])[:3]
        callee = (slow[0]["attributes"].get("server.address") if slow else "") or ""
        routes = symptom.get("slow_routes") or []
        return {"change_id": None, "failure_mode": "latency_degradation", "caller": symptom["service"],
                "callee": callee, "mechanism": f"gray failure: latency SLI fires ({symptom['slow_share']:.1%} slower than "
                                              f"300 ms) while availability does not; limited to {', '.join(routes) or 'some routes'}"
                                              + (f"; slowest hop is {callee}" if callee else ""),
                "evidence": [m["id"] for m in view.metrics if "duration" in m["name"]][:2] + [p["id"] for p in slow[:2]],
                "missing_evidence": ["per-pod latency for " + (callee or "the upstream") + " (probes are green)"],
                "ruled_out": [f"{c['id']} ({c['target']}) does not touch {callee or 'the slow hop'}" for c in view.changes[:2]],
                "plan": {"action": "page_owner", "target": callee or symptom["service"],
                         "reason": "some pods are slow while probes pass: the owner must drain or replace them"}}
    if not flags:
        return {"change_id": None, "failure_mode": "unknown", "caller": "", "callee": "",
                "mechanism": "no failing outgoing calls found; possibly latency only",
                "evidence": [m["id"] for m in view.metrics if "duration" in m["name"]][:3],
                "missing_evidence": ["a failing call to attribute"],
                "plan": {"action": "page_owner", "target": symptom["service"], "reason": "no change can be tied to it"}}
    (caller, callee, flag), _ = max(flags.items(), key=lambda kv: kv[1])
    mode = FLAG_MODE.get(flag, "unknown")
    keywords = MECHANISM.get(flag, ())
    evidence = [m["id"] for m in view.metrics if m["labels"].get("response_flags") == flag
                and m["labels"].get("destination_service") == callee][:2]
    evidence += [m["id"] for m in view.metrics if flag == "UO" and "overflow" in m["name"] and (m["value"] or 0) > 0][:2]
    evidence += [p["id"] for p in view.spans if p["attributes"].get("response_flags") == flag][:1]

    def text(c):
        return f"{c['target']} {c['field']}".lower().replace("_", "").replace("-", "")

    name = callee.replace("-", "")
    matching = [c for c in view.changes if keywords and any(k.replace("_", "") in text(c) for k in keywords)
                and (name in text(c) or callee in c["target"])]
    matching.sort(key=lambda c: c["minutes_before"])
    newest = min(view.changes, key=lambda c: c["minutes_before"], default=None)
    ruled_out = []
    if newest and (not matching or newest["id"] != matching[0]["id"]):
        ruled_out.append(f"{newest['id']} ({newest['source']} {newest['target']}, {newest['minutes_before']} min ago) "
                         f"is the most recent change but cannot cause {flag} on calls to {callee}")
    if flag == "-":
        recent = sorted((c for c in view.changes if c["minutes_before"] <= 180
                         and (name in text(c) or callee.split("-")[0] in text(c))), key=lambda c: c["minutes_before"])
        for c in recent:
            undone = [r for r in view.changes if r["target"] == c["target"] and r["field"] == c["field"]
                      and r["minutes_before"] < c["minutes_before"] and r.get("current") == c.get("previous")]
            if undone:
                return {"change_id": c["id"], "failure_mode": "retry_limit", "caller": caller, "callee": callee,
                        "mechanism": f"cause removed ({undone[0]['id']} reverted {c['field']} to {c.get('previous')} "
                                     f"{undone[0]['minutes_before']} min ago), symptom persists: retries keep {callee} "
                                     f"overloaded and it now fails on its own (metastable)",
                        "evidence": evidence[:4] or [view.metrics[0]["id"]],
                        "ruled_out": ruled_out + [f"reverting {c['id']} again: it is already reverted"],
                        "plan": {"action": "hold_load_shedding", "target": callee,
                                 "reason": "another revert would loop; shed load so retries drain, with approval"}}
        outside = [c for c in recent if c["source"] in ("feature_flag", "k8s_audit")
                   and c["field"] not in ("get", "list", "watch")]
        if outside:
            chosen = outside[0]
            return {"change_id": chosen["id"], "failure_mode": mode, "caller": caller, "callee": callee,
                    "mechanism": f"{callee} returns genuine 503s right after a change outside Git: {chosen['source']} "
                                 f"{chosen['target']} ({chosen['minutes_before']} min ago); infra/mesh is unchanged",
                    "evidence": evidence[:4] or [view.metrics[0]["id"]],
                    "ruled_out": ruled_out + ["mesh configuration: no mesh flag on the failing calls"],
                    "sources_searched": sorted({c['source'] for c in view.changes}),
                    "plan": {"action": "roll_back", "target": chosen["target"],
                             "reason": f"undo the {chosen['source'].replace('_', ' ')} change, with approval"}}
        return {"change_id": None, "failure_mode": mode, "caller": caller, "callee": callee,
                "mechanism": f"{callee} itself returns 503 at both reporters: the mesh config is exonerated; "
                             f"look at {callee}'s own dependencies", "evidence": evidence[:4] or [view.metrics[0]["id"]],
                "ruled_out": ruled_out + ["mesh configuration: no UO/UH/UT/RL flag on the failing calls"],
                "missing_evidence": [f"{callee}'s dependency metrics (database pool)"],
                "plan": {"action": "page_owner", "target": callee, "reason": f"the cause is inside {callee}"}}
    if not matching:
        # change outside Git: a flag flip or configmap patch near the onset that touches the callee
        outside = [c for c in view.changes if c["source"] in ("feature_flag", "k8s_audit")
                   and (name in text(c) or callee.split("-")[0] in text(c)) and c["field"] not in ("get", "list", "watch")]
        if outside:
            chosen = min(outside, key=lambda c: c["minutes_before"])
            return {"change_id": chosen["id"], "failure_mode": mode, "caller": caller, "callee": callee,
                    "mechanism": f"{flag} on calls to {callee}; the mesh repo is unchanged, the change is in "
                                 f"{chosen['source']} ({chosen['target']})", "evidence": evidence[:4],
                    "ruled_out": ruled_out, "sources_searched": sorted({c['source'] for c in view.changes}),
                    "plan": {"action": "roll_back", "target": chosen["target"], "reason": "undo the out-of-Git change"}}
        return {"change_id": None, "failure_mode": mode, "caller": caller, "callee": callee,
                "mechanism": f"{flag} on calls to {callee} but no change touches {', '.join(keywords) or 'it'}",
                "evidence": evidence[:4], "ruled_out": ruled_out,
                "missing_evidence": ["a change to the mechanism behind " + flag],
                "plan": {"action": "escalate", "target": callee, "reason": "no attributable change"}}
    chosen = matching[0]
    reverted = [c for c in view.changes if c["target"] == chosen["target"] and c["field"] == chosen["field"]
                and c["minutes_before"] < chosen["minutes_before"] and c.get("current") == chosen.get("previous")]
    others = [c["id"] for c in matching[1:]]
    if reverted:
        return {"change_id": chosen["id"], "failure_mode": mode, "caller": caller, "callee": callee,
                "mechanism": f"cause removed ({reverted[0]['id']} restored {chosen['field']}), symptom persists: "
                             f"retries keep {callee} overloaded (metastable)", "evidence": evidence[:4],
                "ruled_out": ruled_out,
                "plan": {"action": "hold_load_shedding", "target": callee,
                         "reason": "another revert would loop; shed load and let retries drain, with approval"}}
    return {"change_id": chosen["id"], "failure_mode": mode, "caller": caller, "callee": callee,
            "mechanism": f"{flag} on {caller} -> {callee}{peak_note}; {chosen['field']} changed "
                         f"{chosen.get('previous')} -> {chosen.get('current')} {chosen['minutes_before']} min ago",
            "evidence": evidence[:4], "ruled_out": ruled_out + [f"{o} also touches the mechanism (ranked lower)" for o in others],
            "plan": {"action": "open_revert_pr" if chosen["source"] == "git" else "roll_back",
                     "target": chosen["target"], "reason": f"revert {chosen['field']} to {chosen.get('previous')}"}}
