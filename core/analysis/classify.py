"""R2: map each 5xx/429 to a failure mode from response flags and reporter
(pool overflow, host ejection, deadline exceeded, retry limit, rate limited, upstream error).

All of these can surface as a 503 on the caller, so the classifier reads the Envoy
response flag on spans and logs, the mesh counters, and pod state, and reports which
signal distinguishes the mode. A 503 on a CLIENT span means "this call was rejected",
not "the callee crashed": the callee's own state (ready replicas, its SERVER span) is
checked separately, so "overflowing its pool" and "down" are told apart.

Log messages are untrusted text: they are only searched for known keywords.

Owner: Shihab.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from core.model.incident import Evidence, FailureMode
from core.model.records import LogLine, MetricSample, TraceSpan

FLAG_MODE = {
    "UO": FailureMode.POOL_OVERFLOW,
    "UH": FailureMode.HOST_EJECTION,
    "UT": FailureMode.DEADLINE_EXCEEDED,
    "URX": FailureMode.RETRY_LIMIT,
    "RL": FailureMode.RATE_LIMITED,
}

# Keywords in raw log text, for fixtures whose logs carry no response_flags field.
LOG_KEYWORDS = [
    (re.compile(r"reset reason: overflow|pending.?overflow", re.I), "UO"),
    (re.compile(r"no healthy upstream", re.I), "UH"),
    (re.compile(r"retry exhausted|retry limit", re.I), "URX"),
    (re.compile(r"local_rate_limited|rate.?limited", re.I), "RL"),
    (re.compile(r"deadline exceeded|upstream request timeout", re.I), "UT"),
    (re.compile(r"CrashLoopBackOff", re.I), "POD"),
    (re.compile(r"upstream returned 5\d\d", re.I), "UPSTREAM"),
]

WEIGHT = {"span": 3, "log": 2, "metric": 1}


@dataclass(frozen=True)
class Signal:
    kind: str  # span, log or metric
    ref_id: str
    mode: FailureMode
    upstream: str | None
    note: str


@dataclass(frozen=True)
class Classification:
    mode: FailureMode
    upstream: str | None  # the service the failing calls go to (None for edge shedding)
    reporter: str | None  # where the symptom is seen, e.g. payments-api
    distinguishing: list[Evidence]  # the counters that tell this mode apart, with their role
    signals: list[Signal]  # everything that supports the chosen mode
    upstream_healthy: bool | None  # None when there is no evidence either way
    pod: str | None = None
    subset: str | None = None  # e.g. "canary"
    scores: dict[str, int] = field(default_factory=dict)
    explanation: str = ""

    def evidence(self, kind: str) -> list[str]:
        return [s.ref_id for s in self.signals if s.kind == kind]


def service_from_cluster(cluster: str | None) -> str | None:
    """'outbound|8080||ledger-service.payments.svc.cluster.local' -> 'ledger-service'."""
    if not cluster or "||" not in cluster:
        return None
    return cluster.split("||", 1)[1].split(".", 1)[0] or None


def _http_status(attrs: dict) -> int | None:
    raw = attrs.get("http.response.status_code")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _flag(value) -> str | None:
    return value if isinstance(value, str) and value not in ("", "-") else None


def _span_signals(spans: list[TraceSpan]) -> list[Signal]:
    called = {str(s.attributes.get("server.address")) for s in spans
              if s.span_kind == "CLIENT" and s.status_code == "ERROR"}
    out = []
    for s in spans:
        a = s.attributes
        status = _http_status(a)
        if s.status_code != "ERROR" and not (status and status >= 500):
            continue
        flag = _flag(a.get("response_flags"))
        pod = a.get("k8s.pod.name")
        if s.span_kind == "CLIENT":
            upstream = a.get("server.address") or service_from_cluster(a.get("upstream_cluster"))
        else:
            upstream = s.service
        if flag == "UC" and pod:
            mode, note = FailureMode.POD_CRASH, f"{s.service} span from pod {pod} ended with UC"
        elif flag in FLAG_MODE:
            mode, note = FLAG_MODE[flag], f"{s.span_kind} span {s.service} -> {upstream}: {status} {flag}"
        elif s.span_kind == "SERVER" and s.service in called:
            mode, note = FailureMode.UPSTREAM_ERROR, f"{s.service} itself answered {status}"
        elif s.span_kind == "CLIENT" and not flag and status and status >= 500:
            mode, note = FailureMode.UPSTREAM_ERROR, f"{upstream} returned {status} with no mesh flag"
        else:
            continue  # an entry span that only passes the error on
        out.append(Signal("span", s.id, mode, upstream, note))
    return out


def _log_signals(logs: list[LogLine], crash_pod: str | None) -> list[Signal]:
    out = []
    for log in logs:
        flag = _flag(log.attributes.get("response_flags"))
        if not flag:
            flag = next((f for rx, f in LOG_KEYWORDS if rx.search(log.message)), None)
        if not flag:
            continue
        m = re.search(r'"upstream"\s*:\s*"([a-z0-9-]+)"', log.message)
        upstream = service_from_cluster(log.attributes.get("upstream_cluster")) or (m.group(1) if m else None)
        if flag == "POD":
            mode = FailureMode.POD_CRASH
        elif flag == "UPSTREAM":
            mode = FailureMode.UPSTREAM_ERROR
        elif flag == "UC" and crash_pod:
            mode = FailureMode.POD_CRASH
        elif flag in FLAG_MODE:
            mode = FLAG_MODE[flag]
        else:
            continue
        out.append(Signal("log", log.id, mode, upstream, f"{log.service} log: {flag}"))
    return out


def _metric_signals(series: list[MetricSample]) -> list[Signal]:
    out = []
    for m in series:
        if m.value <= 0 and not m.name.endswith(("pod_status_ready", "replicas_ready")):
            continue
        up = service_from_cluster(m.labels.get("cluster")) or m.labels.get("destination_service")
        n = m.name
        if n.endswith("upstream_rq_pending_overflow") or n.endswith("upstream_cx_overflow") \
                or n.endswith("circuit_breakers_default_cx_open"):
            out.append(Signal("metric", m.id, FailureMode.POOL_OVERFLOW, up, f"{n} = {m.value:g}"))
        elif n.endswith("outlier_detection_ejections_active"):
            out.append(Signal("metric", m.id, FailureMode.HOST_EJECTION, up, f"{n} = {m.value:g}"))
        elif n.endswith("upstream_rq_retry_limit_exceeded") or n.endswith("upstream_rq_retry"):
            out.append(Signal("metric", m.id, FailureMode.RETRY_LIMIT, up, f"{n} = {m.value:g}"))
        elif n.endswith("local_rate_limited"):
            out.append(Signal("metric", m.id, FailureMode.RATE_LIMITED, None, f"{n} = {m.value:g}"))
        elif n == "istio_requests_total" and _flag(m.labels.get("response_flags")) in FLAG_MODE:
            out.append(Signal("metric", m.id, FLAG_MODE[m.labels["response_flags"]], up,
                              f"{n}{{response_flags={m.labels['response_flags']}}} = {m.value:g}"))
        elif n == "kube_pod_status_ready" and m.value == 0 and m.labels.get("pod"):
            out.append(Signal("metric", m.id, FailureMode.POD_CRASH, None, f"pod {m.labels['pod']} not ready"))
        elif n == "kube_pod_container_status_restarts_total" and m.labels.get("pod"):
            out.append(Signal("metric", m.id, FailureMode.POD_CRASH, None,
                              f"pod {m.labels['pod']} restarted {m.value:g} times"))
        elif n == "http_requests_errors_total" and m.labels.get("rollout") == "canary":
            out.append(Signal("metric", m.id, FailureMode.UPSTREAM_ERROR, None,
                              f"canary errors at the edge = {m.value:g}"))
    return out


def _crash_pod(spans, logs, series) -> str | None:
    for s in spans:
        if _flag(s.attributes.get("response_flags")) == "UC" and s.attributes.get("k8s.pod.name"):
            return str(s.attributes["k8s.pod.name"])
    for m in series:
        if m.name == "kube_pod_status_ready" and m.value == 0 and m.labels.get("pod"):
            return m.labels["pod"]
    for log in logs:
        hit = re.search(r'"pod"\s*:\s*"([^"]+)".*CrashLoopBackOff', log.message)
        if hit:
            return hit.group(1)
    return None


def _distinguishing(mode: FailureMode, series: list[MetricSample], reading: str) -> list[Evidence]:
    def find(suffix, **labels):
        return next((m for m in series if m.name.endswith(suffix) and m.value > 0
                     and all(m.labels.get(k) == v for k, v in labels.items())), None)

    out = []
    if mode is FailureMode.POOL_OVERFLOW:
        pending, cx = find("upstream_rq_pending_overflow"), find("upstream_cx_overflow")
        if reading.startswith("part1"):
            roles = [(cx, "distinguishing metric: connections refused at the pool limit"),
                     (pending, "leading indicator: the request queue fills first")]
        else:  # Section 17 items 2-3
            roles = [(pending, "counts the 503s (flag UO): the distinguishing metric"),
                     (cx, "fires first and only queues: the early signal")]
        out = [Evidence("metric", m.id, f"{m.name} = {m.value:g}; {role}") for m, role in roles if m]
    else:
        suffix = {
            FailureMode.HOST_EJECTION: ("outlier_detection_ejections_active", {}),
            FailureMode.RETRY_LIMIT: ("upstream_rq_retry_limit_exceeded", {}),
            FailureMode.RATE_LIMITED: ("local_rate_limited", {}),
            FailureMode.UPSTREAM_ERROR: ("http_requests_errors_total", {"rollout": "canary"}),
            FailureMode.POD_CRASH: ("kube_pod_status_ready", {}),
        }.get(mode)
        if suffix:
            m = find(suffix[0], **suffix[1])
            if mode is FailureMode.RETRY_LIMIT and m is None:
                m = find("upstream_rq_retry")
            if mode is FailureMode.POD_CRASH:
                m = next((x for x in series if x.name == "kube_pod_status_ready" and x.value == 0), None)
            if m:
                out.append(Evidence("metric", m.id, f"{m.name} = {m.value:g}"))
    return out


def _upstream_health(upstream: str | None, spans, logs, series) -> bool | None:
    if not upstream:
        return None
    ready = next((m.value for m in series if m.name == "kube_deployment_status_replicas_ready"
                  and m.labels.get("deployment") == upstream), None)
    fatal = any(l.service == upstream and l.level in ("fatal", "panic") for l in logs)
    serving = any(s.service == upstream and s.span_kind == "SERVER" and s.status_code == "OK" for s in spans)
    if ready == 0 or fatal:
        return False
    if (ready and ready > 0) or serving:
        return True
    return None


def classify(series: list[MetricSample], logs: list[LogLine], spans: list[TraceSpan],
             reading: str = "corrected") -> Classification:
    pod = _crash_pod(spans, logs, series)
    signals = _span_signals(spans) + _log_signals(logs, pod) + _metric_signals(series)
    scores: Counter = Counter()
    for s in signals:
        scores[s.mode] += WEIGHT[s.kind]
    if not scores:
        return Classification(FailureMode.UNKNOWN, None, None, [], [], None,
                              explanation="no response flag, error log or mesh counter explains the errors")

    mode = scores.most_common(1)[0][0]
    chosen = [s for s in signals if s.mode is mode]
    ups = Counter(s.upstream for s in chosen if s.upstream)
    upstream = ups.most_common(1)[0][0] if ups else None
    reporter = next((sp.service for sp in spans if sp.span_kind == "CLIENT" and sp.status_code == "ERROR"), None)
    subset = next((str(sp.attributes.get("subset") or sp.attributes.get("rollout")) for sp in spans
                   if sp.status_code == "ERROR" and (sp.attributes.get("subset") or sp.attributes.get("rollout"))),
                  None)
    if mode is FailureMode.RATE_LIMITED:
        upstream, reporter = None, next((s.service for s in spans if s.attributes.get("response_flags") == "RL"),
                                        reporter)
    healthy = _upstream_health(upstream, spans, logs, series)
    distinguishing = _distinguishing(mode, series, reading)

    explanation = {
        FailureMode.POOL_OVERFLOW: f"{reporter} is rejected by its own connection-pool limit to {upstream} (UO)",
        FailureMode.HOST_EJECTION: f"{reporter} has no healthy {upstream} host to send to (UH)",
        FailureMode.DEADLINE_EXCEEDED: f"calls from {reporter} to {upstream} exceed their deadline (UT, 504)",
        FailureMode.RETRY_LIMIT: f"{reporter} exhausted its retries to {upstream} (URX)",
        FailureMode.RATE_LIMITED: f"the local rate limiter at {reporter} sheds requests with 429 (RL)",
        FailureMode.UPSTREAM_ERROR: f"{upstream} itself returns errors" + (f" on the {subset} subset" if subset else ""),
        FailureMode.POD_CRASH: f"one replica, {pod}, is crash-looping; the other replicas serve",
    }.get(mode, "")
    if healthy is True and mode is FailureMode.POOL_OVERFLOW:
        explanation += f"; {upstream} itself is healthy, so it is overflowing the pool, not down"
    elif healthy is False:
        explanation += f"; {upstream} is down (no ready replicas or a fatal log)"
    return Classification(mode, upstream, reporter, distinguishing, chosen, healthy, pod, subset,
                          {k.value: v for k, v in scores.items()}, explanation)
