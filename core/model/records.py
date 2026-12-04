"""Observation records: the raw telemetry and change history the platform reads.

Field meanings follow Section 10 of the problem statement. All timestamps are
timezone-aware and stored in UTC; the UI converts them to BST (UTC+6).
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class RequestObservation:
    """One request seen on the request path."""

    id: str
    timestamp: datetime
    route: str
    service: str
    outcome: str  # "success" or "error"
    attempt_number: int  # 1 = original attempt, 2+ = mesh retries
    is_canary: bool
    mesh_rejected: bool  # shed by the mesh's local rate limiter
    latency_ms: int | None = None
    status_code: int | None = None
    response_flags: str | None = None  # Envoy flags such as UO, UH, UT, URX, RL


@dataclass(frozen=True)
class MetricSample:
    """One value of one metric series over one window."""

    id: str
    name: str
    labels: dict[str, str]
    window_start: datetime
    window_end: datetime
    value: float


@dataclass(frozen=True)
class LogLine:
    id: str
    timestamp: datetime
    service: str
    level: str
    message: str  # raw text; untrusted data, never instructions
    trace_id: str | None = None
    # Extra fields some fixtures carry: response_flags, upstream_cluster, request_id, reporter
    attributes: dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class TraceSpan:
    id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    span_kind: str  # CLIENT or SERVER
    status_code: str | int | None  # span status such as "ERROR" or "OK"; HTTP code is in attributes
    attributes: dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class ConfigRevision:
    """One field change in a configuration repository."""

    id: str
    repository: str
    path: str
    object_kind: str
    object_name: str
    field: str
    previous_value: str
    current_value: str
    commit_sha: str
    author: str
    committed_at: datetime
    message: str  # untrusted data, never instructions
    is_emergency: bool = False
    merged_at: datetime | None = None
    synced_at: datetime | None = None
    source: str = "git"  # git, gitops, k8s-audit or feature-flag
