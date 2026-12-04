"""R3: affected services and routes, internal vs user-visible error rate, retry amplification.

The blast radius is the narrowest set that contains every failure:
- services: the hops on the edge path from the edge down to the failing call, nothing wider.
  Services that only share a namespace, a team or a dependency in the other direction stay out.
- routes: each route with its user-visible requests and error rate (after the R1 exclusions).
- internal vs user-visible: the internal rate counts every attempt inside the mesh; the
  user-visible rate is the R1 indicator. Retried attempts are charged to the budget once.

Owner: Shihab.
"""

from __future__ import annotations

from collections import defaultdict

from core.analysis.classify import Classification
from core.analysis.exclusions import apply_rules, enabled_rules
from core.analysis.sli import edge_requests
from core.model.config import PlatformConfig
from core.model.incident import BlastRadius, FailureMode, RouteImpact, SliResult
from core.model.records import MetricSample, RequestObservation


def measure(requests: list[RequestObservation], series: list[MetricSample], sli: SliResult,
            cls: Classification, context: dict, config: PlatformConfig,
            reading: str = "corrected") -> BlastRadius:
    edge = config.edge_service
    rows = edge_requests(requests, edge, config)
    kept, _ = apply_rules(rows, enabled_rules(config))

    user_requests = sli.total
    user_errors = sli.total - sli.good
    user_rate = 1 - sli.sli

    impact = _route_impact(rows, kept)
    routes = [r.route for r in impact if r.raw_errors]

    services, roles, scope = _affected(cls, context, edge, impact)
    not_affected = _not_affected(services, context, config)

    internal = _internal(rows, series, user_errors, user_rate, reading)
    notes = list(internal.pop("notes"))
    if cls.pod:
        notes.append(_replica_note(series, cls.pod, context))
    if cls.subset:
        notes.append(f"failures stay inside the {cls.subset} subset; the stable traffic is healthy, "
                     f"so the user-visible rate is {user_rate:.2%}")
    shed = sum(1 for r in rows if r.mesh_rejected)
    if shed:
        notes.append(f"{shed:,} requests ({shed / len(rows):.1%}) were shed by the mesh's local rate "
                     f"limiter: reported here, not counted as application failures")
    if abs(internal["rate"] - user_rate) > 1e-9:
        notes.append(f"error budget charged on the user-visible rate {user_rate:.2%}, "
                     f"not the internal rate {internal['rate']:.2%}")

    return BlastRadius(
        services=services,
        routes=routes,
        user_visible_requests=user_requests,
        user_visible_error_rate=user_rate,
        internal_error_rate=internal["rate"],
        retry_amplification=internal["amplification"],
        counters=internal["counters"],
        scope=scope,
        subset=cls.subset,
        pod=cls.pod,
        roles=roles,
        not_affected=not_affected,
        route_impact=impact,
        user_visible_errors=user_errors,
        internal_basis=internal["basis"],
        load_amplification=internal["load"],
        budget_charged_rate=user_rate,
        counter_refs=internal["refs"],
        notes=notes,
    )


# ---------- routes ----------

def _route_impact(rows: list[RequestObservation], kept: list[RequestObservation]) -> list[RouteImpact]:
    raw = defaultdict(int)
    for r in rows:
        if r.outcome != "success":
            raw[r.route] += 1
    total, bad = defaultdict(int), defaultdict(int)
    for r in kept:
        total[r.route] += 1
        if r.outcome != "success":
            bad[r.route] += 1
    out = []
    for route in sorted(set(total) | set(raw)):
        n = total[route]
        out.append(RouteImpact(route, n, bad[route], bad[route] / n if n else 0.0, raw[route]))
    return sorted(out, key=lambda r: (-r.raw_errors, r.route))


# ---------- services ----------

def _hops(context: dict) -> list[list[str]]:
    """The edge path as hops: ["gateway-edge", "payments-api", ["ledger-service", ...]]."""
    return [list(h) if isinstance(h, list) else [h] for h in context.get("edge_path", [])]


def _affected(cls: Classification, context: dict, edge: str,
              impact: list[RouteImpact]) -> tuple[list[str], dict[str, str], str]:
    if cls.mode == FailureMode.RATE_LIMITED:
        return [edge], {edge: "its local rate limiter shed the requests; the services behind it did not fail"}, "service"

    if cls.mode == FailureMode.POD_CRASH and cls.pod:
        svc = cls.upstream or cls.reporter or "unknown"
        return [svc], {svc: f"one replica, {cls.pod}, is failing; the other replicas serve normally"}, "replica"

    if not any(r.raw_errors for r in impact) and cls.reporter is None:
        return [], {}, "none"

    chain: list[str] = []
    roles: dict[str, str] = {}
    target = cls.reporter or cls.upstream
    for hop in _hops(context):
        if target in hop:
            chain.append(target)
            break
        if len(hop) == 1:
            chain.append(hop[0])
    if edge not in chain:
        chain.insert(0, edge)
    for svc in chain:
        roles[svc] = "users see the errors here" if svc == edge else "passes the failures up to the edge"
    if cls.reporter:
        roles[cls.reporter] = "its calls fail; it reports the errors"
    if cls.upstream and cls.upstream != cls.reporter:
        chain.append(cls.upstream)
        if cls.upstream_healthy:
            roles[cls.upstream] = "the calls to it fail at the caller; the service itself is healthy"
        elif cls.upstream_healthy is False:
            roles[cls.upstream] = "the service the failing calls go to; it is unhealthy"
        else:
            roles[cls.upstream] = "the service the failing calls go to"
    if cls.subset:
        scope = "route"
    elif sum(1 for r in impact if r.raw_errors) == 1:
        scope = "route"
    else:
        scope = "service"
    return chain, roles, scope


def _not_affected(services: list[str], context: dict, config: PlatformConfig) -> list[str]:
    on_path = {s for hop in _hops(context) for s in hop}
    known = [s.get("id") for s in context.get("services", [])] or [s.id for s in config.services]
    out = []
    for svc in known:
        if svc in services:
            continue
        if svc in on_path:
            out.append(f"{svc}: on the edge path, but no failing calls to it")
        else:
            out.append(f"{svc}: not on the edge request path (sharing a namespace or team does not count)")
    return out


# ---------- internal vs user-visible ----------

def _metric(series: list[MetricSample], suffix: str) -> tuple[float | None, list[str]]:
    found = [m for m in series if m.name.endswith(suffix)]
    if not found:
        return None, []
    return sum(m.value for m in found), [m.id for m in found]


def _internal(rows: list[RequestObservation], series: list[MetricSample], user_errors: int,
              user_rate: float, reading: str) -> dict:
    total, r_total = _metric(series, "upstream_rq_total")
    retry, r_retry = _metric(series, "upstream_rq_retry")
    saved, r_saved = _metric(series, "upstream_rq_retry_success")

    if total is not None and retry is not None:
        saved = saved or 0.0
        original = total - retry
        failed_attempts = user_errors + retry  # first attempts that failed + every retry that failed
        first_failures = user_errors + saved  # requests whose first attempt failed
        per_failed = failed_attempts / first_failures if first_failures else None
        load = total / original if original else None
        counters = {"upstream_rq_total": total, "upstream_rq_retry": retry,
                    "upstream_rq_retry_success": saved, "requests_received": original,
                    "failed_requests": float(user_errors), "failed_attempts": failed_attempts}
        refs = r_total + r_retry + r_saved
        if reading == "part1":
            rate = failed_attempts / original if original else 0.0
            amp = rate / user_rate if user_rate else per_failed
            basis = (f"failed attempts {failed_attempts:,.0f} / requests received {original:,.0f} "
                     f"(Part I reading)")
            notes = [f"retry amplification {amp:.1f}x = internal {rate:.1%} / user-visible {user_rate:.1%}"]
        else:
            rate = failed_attempts / total if total else 0.0
            amp = per_failed
            basis = f"failed attempts {failed_attempts:,.0f} / attempts sent {total:,.0f} (Section 17 reading)"
            notes = [f"each failed request made {per_failed:.0f} attempts; load amplification "
                     f"{load:.2f}x = attempts {total:,.0f} / (attempts - retries) {original:,.0f}"]
        notes.append(f"{retry:,.0f} retried attempts belong to {user_errors:,} requests already counted "
                     f"as failed, so the budget counts them once")
        return {"rate": rate, "amplification": amp, "load": load, "counters": counters,
                "refs": refs, "basis": basis, "notes": notes}

    # No retry counters: measure inside the mesh from the request rows instead.
    attempts = len(rows)
    failed = sum(1 for r in rows if r.outcome != "success")
    retried = sum(1 for r in rows if r.attempt_number > 1)
    rate = failed / attempts if attempts else 0.0
    counters = {"attempts_seen": float(attempts), "failed_attempts": float(failed),
                "retried_attempts": float(retried)}
    if retried:
        first_fail = sum(1 for r in rows if r.attempt_number == 1 and r.outcome != "success")
        amp = failed / first_fail if first_fail else None
        note = f"no retry counters; {retried:,} retried attempts read from the request rows"
    else:
        amp = 1.0
        note = "no retried attempts: every failure is counted once"
    return {"rate": rate, "amplification": amp, "load": attempts / (attempts - retried) if attempts > retried else None,
            "counters": counters, "refs": [], "notes": [note],
            "basis": f"every failed row {failed:,} / every row {attempts:,} (before exclusions)"}


def _replica_note(series: list[MetricSample], pod: str, context: dict) -> str:
    ready, _ = _metric(series, "replicas_ready")
    spec, _ = _metric(series, "spec_replicas")
    pods = [p for group in context.get("pods", {}).values() for p in group]
    total = int(spec) if spec is not None else len(pods)
    healthy = int(ready) if ready is not None else max(total - 1, 0)
    return f"{pod} is the only failing replica: {healthy} of {total} replicas are ready"
