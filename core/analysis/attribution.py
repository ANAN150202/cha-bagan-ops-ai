"""R2: rank candidate causes by mechanism (object, field, old/new value, change event),
with metric, log and trace evidence and ruled-out alternatives; decline when evidence is missing.

Attribution is by mechanism, not by recency:
  1. classify.py says what kind of failure it is (pool overflow, host ejection, ...).
  2. Only changes to fields that can produce that failure, on an object that routes to
     the affected service, are candidates. The live (latest) change to that field wins.
  3. The claim needs at least one metric series, one log line and one trace span. If any
     is missing, the change is reported as "correlated with" and sent to review.
  4. Everything else is listed as ruled out, with the reason.

Retry-limit and single-pod failures are declined on purpose: a retry policy amplifies a
failure but does not cause it, and one crashed replica is not a configuration change.

Owner: Arafat.
"""

from __future__ import annotations

from datetime import datetime

from core.analysis.classify import Classification, classify
from core.model.incident import Attribution, Evidence, FailureMode
from core.model.records import ConfigRevision, LogLine, MetricSample, TraceSpan

# Field patterns that can produce each failure mode, strongest first.
MECHANISM_FIELDS: dict[FailureMode, list[str]] = {
    FailureMode.POOL_OVERFLOW: ["maxConnections", "http1MaxPendingRequests", "maxRequestsPerConnection",
                                "http2MaxRequests", "connectionPool"],
    FailureMode.HOST_EJECTION: ["outlierDetection"],  # plus any field the upstream's crash log names
    FailureMode.DEADLINE_EXCEEDED: ["perTryTimeout", "timeout"],
    FailureMode.RATE_LIMITED: ["token_bucket", "ratelimit", "rate_limit", "local_rate"],
    FailureMode.UPSTREAM_ERROR: ["subsets", "version", "image"],
}
AMPLIFIER_FIELDS = ["retries", "retryOn", "attempts"]
# Failures caused by a limit being too low: only a lowered limit can explain them.
LIMIT_MODES = (FailureMode.POOL_OVERFLOW, FailureMode.RATE_LIMITED)


def _raised(rev: ConfigRevision) -> bool:
    try:
        return float(rev.current_value) >= float(rev.previous_value)
    except (TypeError, ValueError):
        return False


def _token(service: str | None) -> str | None:
    """'ledger-service' -> 'ledger', 'gateway-edge' -> 'gateway': the name stem that
    config objects routing to this service carry (DestinationRule ledger-service,
    VirtualService payments-to-ledger, EnvoyFilter gateway-local-ratelimit)."""
    if not service:
        return None
    return service.removesuffix("-service").split("-")[0]


def _leaf(field: str) -> str:
    return field.rsplit(".", 1)[-1]


def _routes_to(rev: ConfigRevision, service: str | None) -> bool:
    tok = _token(service)
    return bool(tok) and (rev.object_name == service or tok in rev.object_name.split("-"))


def _field_rank(rev: ConfigRevision, c: Classification, logs: list[LogLine]) -> int | None:
    """Position of the first mechanism pattern this revision's field matches, or None."""
    patterns = MECHANISM_FIELDS.get(c.mode, [])
    if c.mode in LIMIT_MODES and _raised(rev):
        return None  # raising a limit cannot make requests overflow it
    for i, p in enumerate(patterns):
        if p.lower() in rev.field.lower():
            return i
    if c.mode is FailureMode.HOST_EJECTION and c.upstream:
        leaf = _leaf(rev.field)
        if any(l.service == c.upstream and l.level in ("error", "fatal") and leaf in l.message for l in logs):
            return len(patterns)
    return None


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M UTC")


def _target_service(c: Classification) -> str | None:
    return c.reporter if c.mode is FailureMode.RATE_LIMITED else c.upstream


def _evidence(c: Classification, cause: ConfigRevision, series: list[MetricSample],
              logs: list[LogLine], spans: list[TraceSpan], edge: str) -> tuple[list[Evidence], list[str]]:
    """Evidence for the claim, mechanism signals first, then related records. Returns
    (evidence, missing kinds)."""
    ev: list[Evidence] = [Evidence("revision", cause.id, f"commit {cause.commit_sha}: {cause.field} "
                                                          f"{cause.previous_value} -> {cause.current_value}")]
    seen = {cause.id}

    def add(kind, ref, note):
        if ref not in seen:
            seen.add(ref)
            ev.append(Evidence(kind, ref, note))

    for d in c.distinguishing:
        add("metric", d.ref_id, d.note)
    for s in c.signals:
        add(s.kind, s.ref_id, s.note)

    obj = f"{cause.object_kind}/{cause.object_name}"
    leaf = _leaf(cause.field)
    target = _target_service(c)
    if not any(e.kind == "metric" for e in ev):
        for m in series:
            if m.name == "http_requests_errors_total" and m.labels.get("source") == edge and m.value > 0:
                add("metric", m.id, f"user-visible errors at the edge = {m.value:g} (symptom, not mechanism)")
                break
    for l in logs:  # logs that name the object or the field back the claim directly
        if obj in l.message or leaf in l.message:
            add("log", l.id, f"{l.service} log names {obj if obj in l.message else leaf}")
    if not any(e.kind == "span" for e in ev) and target:
        for s in spans:
            if s.status_code == "ERROR" and (s.service == target or s.attributes.get("server.address") == target):
                add("span", s.id, f"{s.service} {s.span_kind} span in error")
    missing = [k for k in ("metric", "log", "span") if not any(e.kind == k for e in ev)]
    return ev, missing


def _ruled_out(c: Classification, cause: ConfigRevision | None, candidates: list[ConfigRevision],
               all_revs: list[ConfigRevision], series: list[MetricSample]) -> list[str]:
    out = []
    if c.upstream and c.upstream_healthy is True and c.mode is FailureMode.POOL_OVERFLOW:
        ready = next((m for m in series if m.name == "kube_deployment_status_replicas_ready"
                      and m.labels.get("deployment") == c.upstream), None)
        proof = f"{ready.value:g} replicas ready ({ready.id})" if ready else "its SERVER spans succeed"
        out.append(f"{c.upstream} failure: ruled out, {proof}")
    if c.reporter and c.upstream and c.reporter != c.upstream and c.mode is FailureMode.POOL_OVERFLOW:
        out.append(f"{c.reporter} broken: ruled out, its calls are rejected by the pool limit it is "
                   f"configured with towards {c.upstream}, not by its own code")
    for r in all_revs:
        if cause is not None and r.id == cause.id:
            continue
        if cause is not None and r.commit_sha == cause.commit_sha:
            continue  # same commit, reported as a companion change
        same_field = cause is not None and (r.object_name, r.field) == (cause.object_name, cause.field)
        if same_field and r.committed_at < cause.committed_at:
            out.append(f"{r.id} ({r.commit_sha}, {_fmt(r.committed_at)}) set {_leaf(r.field)} "
                       f"{r.previous_value} -> {r.current_value}: superseded by {cause.commit_sha}, so "
                       f"{r.current_value} is not the live value and this older change is not the cause")
        elif r not in candidates:
            why = (f"it raised {_leaf(r.field)} {r.previous_value} -> {r.current_value}, and a higher limit "
                   f"cannot cause {c.mode.value}") if c.mode in LIMIT_MODES and _raised(r) else                   f"{_leaf(r.field)} cannot produce {c.mode.value}"
            out.append(f"{r.id} ({r.commit_sha}) on {r.object_kind}/{r.object_name}: ruled out, {why}")
    return out


def _decline(c: Classification, reason: str, missing: list[str], ruled_out: list[str],
             evidence: list[Evidence] | None = None) -> Attribution:
    return Attribution(declined=True, failure_mode=c.mode, evidence=evidence or [],
                       ruled_out=ruled_out, missing_evidence=missing,
                       narrative=f"{c.explanation}. Not attributed: {reason}. Requesting review.")


def rank_candidates(series: list[MetricSample], logs: list[LogLine], spans: list[TraceSpan],
                    revisions: list[ConfigRevision], edge_service: str, now: datetime | None = None,
                    reading: str = "corrected") -> list[Attribution]:
    """Best attribution first, then weaker candidates. One declined Attribution when the
    evidence does not support a specific object, field and value."""
    c = classify(series, logs, spans, reading)
    signal_ev = [Evidence(s.kind, s.ref_id, s.note) for s in c.signals]
    if now is None:
        now = max((m.window_end for m in series), default=None)
    live = [r for r in revisions if now is None or r.committed_at <= now]

    if c.mode is FailureMode.UNKNOWN:
        return [_decline(c, "no failure mode could be read from the telemetry",
                         ["a response flag, error log or mesh counter"], [])]
    if c.mode is FailureMode.POD_CRASH:
        return [_decline(c, f"one replica ({c.pod}) is crash-looping and no configuration change explains it; "
                            f"the service is not named as the cause",
                         ["a change event touching that pod's configuration"],
                         [f"{r.id} ({r.commit_sha}) changes {r.object_name}, unrelated to the crashed pod"
                          for r in live], signal_ev)]
    if c.mode is FailureMode.RETRY_LIMIT:
        amps = [r for r in live if any(p.lower() in r.field.lower() for p in AMPLIFIER_FIELDS)
                and _routes_to(r, c.upstream)]
        note = ""
        if amps:
            a = max(amps, key=lambda r: r.committed_at)
            note = (f" {a.object_kind}/{a.object_name} {_leaf(a.field)} {a.previous_value} -> "
                    f"{a.current_value} (commit {a.commit_sha}) amplifies the failures but does not cause them")
        return [_decline(c, f"{c.upstream} itself returns errors and the mesh retries them;{note}",
                         [f"a change that makes {c.upstream} fail"], [], signal_ev)]

    target = _target_service(c)
    ranked = []
    for r in live:
        rank = _field_rank(r, c, logs)
        if rank is None or not _routes_to(r, target):
            continue
        if c.mode is FailureMode.UPSTREAM_ERROR and c.subset and c.subset not in (r.object_name + r.field):
            continue
        ranked.append((rank, r))
    # The live change to a field supersedes older ones; strongest mechanism first, newest first.
    latest = {}
    for rank, r in ranked:
        key = (r.object_name, r.field)
        if key not in latest or r.committed_at > latest[key][1].committed_at:
            latest[key] = (rank, r)
    candidates = sorted(latest.values(), key=lambda x: (x[0], -x[1].committed_at.timestamp()))
    cand_revs = [r for _, r in candidates]

    if not candidates:
        return [_decline(c, f"no recorded change to a field that can produce {c.mode.value} on an object "
                            f"routing to {target}",
                         [f"a change event for {target}"], _ruled_out(c, None, [], live, series), signal_ev)]

    results = []
    for _, cause in candidates:
        evidence, missing = _evidence(c, cause, series, logs, spans, edge_service)
        ruled = _ruled_out(c, cause, cand_revs, live, series)
        companions = [r for r in live if r.commit_sha == cause.commit_sha and r.id != cause.id]
        also = "".join(f" The same commit also changed {_leaf(r.field)} {r.previous_value} -> {r.current_value}."
                       for r in companions)
        dist = "; ".join(d.note for d in c.distinguishing)
        broken_prev = next((l for l in logs if l.service == c.upstream and l.level in ("error", "fatal")
                            and f"{_leaf(cause.field)}={cause.previous_value}" in l.message), None)
        if broken_prev:
            also += (f" {c.upstream} crashes on {_leaf(cause.field)}={cause.previous_value} ({broken_prev.id}), "
                     f"so the previous value is also broken and rolling back to it is unsafe.")
        claim = (f"{cause.object_kind}/{cause.object_name} {cause.field} changed {cause.previous_value} -> "
                 f"{cause.current_value} in commit {cause.commit_sha} by {cause.author} at "
                 f"{_fmt(cause.committed_at)}.{also}")
        if missing:
            results.append(Attribution(
                declined=True, failure_mode=c.mode, object_kind=cause.object_kind, object_name=cause.object_name,
                field=cause.field, previous_value=cause.previous_value, current_value=cause.current_value,
                change_event=cause.commit_sha, evidence=evidence, ruled_out=ruled, missing_evidence=missing,
                narrative=f"{c.explanation}. Correlated with {claim} Missing {', '.join(missing)} evidence, "
                          f"so this is not presented as the cause. Requesting review."))
            continue
        results.append(Attribution(
            declined=False, failure_mode=c.mode, object_kind=cause.object_kind, object_name=cause.object_name,
            field=cause.field, previous_value=cause.previous_value, current_value=cause.current_value,
            change_event=cause.commit_sha, evidence=evidence, ruled_out=ruled,
            narrative=f"{c.explanation}. Cause: {claim}" + (f" Distinguishing metric: {dist}." if dist else "")))
    return results

