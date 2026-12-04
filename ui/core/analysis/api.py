"""Analysis entry points (owners listed in __init__.py). Other modules call only these functions."""

from __future__ import annotations

from datetime import datetime

from core.model.config import PlatformConfig
from core.model.incident import (
    Attribution,
    BlastRadius,
    BurnResult,
    Severity,
    SliResult,
    Verification,
    Window,
)
from core.model.records import ConfigRevision, LogLine, MetricSample, RequestObservation, TraceSpan

from core.analysis import attribution as _attribution
from core.analysis import blast as _blast
from core.analysis import burn as _burn
from core.analysis import classify as _classify
from core.analysis import severity as _severity
from core.analysis import sli as _sli


def compute_sli(requests: list[RequestObservation], service: str, window: Window,
                config: PlatformConfig) -> SliResult:
    """R1: SLI with each exclusion applied and counted separately."""
    return _sli.compute_sli(requests, service, window, config)


def compute_sli_from_metrics(series: list[MetricSample], service: str, window: Window,
                             config: PlatformConfig) -> SliResult:
    """R1: the same SLI from the metric path, as a second independent route."""
    return _sli.compute_sli_from_metrics(series, service, window, config)


def burn_ladder(requests: list[RequestObservation], service: str, window: Window,
                config: PlatformConfig) -> BurnResult:
    """R1: four-tier multi-window burn rate and error budget, evaluated at window.end."""
    return _burn.burn_ladder(requests, service, window, config)


def rank_candidates(series: list[MetricSample], logs: list[LogLine], spans: list[TraceSpan],
                    revisions: list[ConfigRevision], config: PlatformConfig,
                    now: datetime | None = None, reading: str = "corrected") -> list[Attribution]:
    """R2: candidate causes ranked by mechanism, each with evidence and ruled-out alternatives.

    Returns a single declined Attribution when the evidence does not support a cause.
    `now` is the decision time; changes after it are ignored.
    """
    return _attribution.rank_candidates(series, logs, spans, revisions, config.edge_service, now, reading)


def blast_radius(requests: list[RequestObservation], series: list[MetricSample],
                 logs: list[LogLine], spans: list[TraceSpan], context: dict, window: Window,
                 config: PlatformConfig, reading: str = "corrected") -> BlastRadius:
    """R3: affected services and routes, internal vs user-visible error rate, retry amplification.

    `context` holds the scenario facts: edge_path (the dependency graph), pods, services.
    """
    sli = _sli.compute_sli(requests, config.edge_service, window, config)
    cls = _classify.classify(series, logs, spans, reading)
    return _blast.measure(requests, series, sli, cls, context, config, reading)


def severity(burn: BurnResult, radius: BlastRadius, attribution: Attribution) -> tuple[Severity, str]:
    """R3: severity from measured impact and burn rate, with the reason."""
    return _severity.assess(burn, radius, attribution)


def verify(before: SliResult, after: SliResult, attribution: Attribution,
           config: PlatformConfig) -> Verification:
    """R6/R12: cause removed and symptom resolved, recorded separately."""
    raise NotImplementedError
