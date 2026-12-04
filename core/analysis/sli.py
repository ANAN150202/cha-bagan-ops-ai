"""R1: the service level indicator (SLI) at the edge, from request rows and from metric series.

SLI = successful user-visible requests / total user-visible requests, measured at the
edge request path, after the exclusions in exclusions.py. The two paths are independent
and should give the same answer; showing both is part of R1 (Appendix A.3).

Owner: Arafat.
"""

from __future__ import annotations

from core.analysis.exclusions import RULES, ExclusionRule, apply_rules, enabled_rules
from core.model.config import PlatformConfig
from core.model.errors import DomainError, ErrorCode
from core.model.incident import ExclusionResult, SliResult, Window
from core.model.records import MetricSample, RequestObservation


# ---------- Request path ----------

def edge_requests(requests: list[RequestObservation], service: str,
                  config: PlatformConfig) -> list[RequestObservation]:
    """Requests that count for this service's user-visible indicator.

    For the edge service, every request to a service on the edge path counts. Services
    off the edge path have no user-visible indicator (R1) and are refused.
    """
    info = config.service(service)
    if info is None:
        raise DomainError(ErrorCode.NOT_FOUND, f"Unknown service {service!r}.",
                          "Use a service id from the service directory.")
    if not info.on_edge_path:
        raise DomainError(ErrorCode.INVALID_INPUT,
                          f"{service} is off the edge request path, so it has no user-visible indicator.",
                          "Report it on internal metrics instead.")
    if service == config.edge_service:
        edge = {s.id for s in config.services if s.on_edge_path}
        return [r for r in requests if r.service in edge]
    return [r for r in requests if r.service == service]


def _ratio(good: int, total: int) -> float:
    return good / total if total else 1.0


def _count(requests: list[RequestObservation]) -> tuple[int, int]:
    """(total, good)"""
    return len(requests), sum(1 for r in requests if r.outcome == "success")


def compute_sli(requests: list[RequestObservation], service: str, window: Window,
                config: PlatformConfig) -> SliResult:
    in_scope = edge_requests(requests, service, config)
    rules = enabled_rules(config)
    kept, removed = apply_rules(in_scope, rules)
    total, good = _count(kept)
    raw_total, raw_good = _count(in_scope)

    exclusions = []
    for rule in rules:
        others = [r for r in rules if r.id != rule.id]
        kept_without, _ = apply_rules(in_scope, others)
        total_without, good_without = _count(kept_without)
        exclusions.append(ExclusionResult(
            rule=rule.id,
            removed=removed[rule.id],
            sli_without_rule=_ratio(good_without, total_without),
            explanation=f"removed {removed[rule.id]:,} requests: {rule.condition} ({rule.reason})",
        ))

    return SliResult(
        service=service,
        window=window,
        total=total,
        good=good,
        sli=_ratio(good, total),
        raw_error_rate=1 - _ratio(raw_good, raw_total),
        exclusions=exclusions,
        source="requests",
    )


# ---------- Metric path ----------

def _value(series: list[MetricSample], name: str, **labels: str) -> float | None:
    """Sum of matching series, or None if there is none. Names match on suffix, so
    "upstream_rq_retry" also finds "envoy_cluster_upstream_rq_retry"."""
    found = [m.value for m in series
             if (m.name == name or m.name.endswith("_" + name))
             and all(m.labels.get(k) == v for k, v in labels.items())]
    return sum(found) if found else None


def _edge_total(series: list[MetricSample], name: str, edge: str) -> float:
    """Edge counter without double counting: if an aggregate series (no rollout label)
    exists, use it; otherwise add up the split series."""
    matching = [m for m in series if m.name == name and m.labels.get("source") == edge]
    aggregate = [m for m in matching if "rollout" not in m.labels]
    return sum(m.value for m in (aggregate or matching))


def compute_sli_from_metrics(series: list[MetricSample], service: str, window: Window,
                             config: PlatformConfig) -> SliResult:
    """The same indicator from the edge counters alone.

    - canary-route: subtracts the rollout="canary" series
    - mesh-local-rate-limit: subtracts errors with status="429"
    - retried-attempt: the edge counter already counts each user request once, so nothing
      is subtracted; upstream_rq_retry is reported as what the rule keeps out
    """
    edge = config.edge_service
    total = _edge_total(series, "http_requests_total", edge)
    errors = _edge_total(series, "http_requests_errors_total", edge)
    raw_total, raw_errors = total, errors

    rules = enabled_rules(config)
    removed: dict[str, tuple[float, float]] = {}  # rule -> (requests removed, errors removed)
    for rule in rules:
        if rule.id == "canary-route":
            t = _value(series, "http_requests_total", source=edge, rollout="canary") or 0
            e = _value(series, "http_requests_errors_total", source=edge, rollout="canary") or 0
            removed[rule.id] = (t, e)
        elif rule.id == "mesh-local-rate-limit":
            e = _value(series, "http_requests_errors_total", source=edge, status="429") or 0
            removed[rule.id] = (e, e)
        elif rule.id == "retried-attempt":
            removed[rule.id] = (0, 0)

    for t, e in removed.values():
        total -= t
        errors -= e

    retries = _value(series, "upstream_rq_retry") or 0
    retry_ok = _value(series, "upstream_rq_retry_success") or 0
    exclusions = []
    for rule in rules:
        t, e = removed[rule.id]
        if rule.id == "retried-attempt":
            # Without the rule, every retried attempt would count as another request,
            # and every failed retry as another failure.
            shown = int(retries)
            without = _ratio(int(total + retries - errors - (retries - retry_ok)), int(total + retries))
            note = (f"kept out {shown:,} attempts: upstream_rq_retry "
                    f"(edge counters count each user request once)")
        else:
            shown = int(t)
            without = _ratio(int(total + t - errors - e), int(total + t))
            note = f"removed {shown:,} requests: {_metric_condition(rule)} ({rule.reason})"
        exclusions.append(ExclusionResult(rule=rule.id, removed=shown,
                                          sli_without_rule=without, explanation=note))

    total_i, errors_i = int(total), int(errors)
    return SliResult(
        service=service,
        window=window,
        total=total_i,
        good=total_i - errors_i,
        sli=_ratio(total_i - errors_i, total_i),
        raw_error_rate=(raw_errors / raw_total) if raw_total else 0.0,
        exclusions=exclusions,
        source="metrics",
    )


def _metric_condition(rule: ExclusionRule) -> str:
    return {
        "canary-route": 'rollout = "canary"',
        "mesh-local-rate-limit": 'status = "429"',
    }.get(rule.id, rule.condition)


__all__ = ["RULES", "compute_sli", "compute_sli_from_metrics", "edge_requests"]
