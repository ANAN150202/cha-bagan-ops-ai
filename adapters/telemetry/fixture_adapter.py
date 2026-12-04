"""Fixture adapter: serves one loaded scenario through the telemetry and change ports.

Implements MetricsQuery, LogQuery, TraceQuery and ChangeEvent from core.ports.
"""

from __future__ import annotations

from core.model.incident import Window
from core.model.records import ConfigRevision, LogLine, MetricSample, RequestObservation, TraceSpan

from adapters.telemetry.fixture_loader import Scenario


def _inside(ts, window: Window) -> bool:
    return window.start <= ts < window.end


class FixtureTelemetry:
    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario

    # MetricsQuery
    def requests(self, window: Window, service: str | None = None) -> list[RequestObservation]:
        return [r for r in self.scenario.requests
                if _inside(r.timestamp, window) and (service is None or r.service == service)]

    def series(self, name: str, window: Window, labels: dict[str, str] | None = None) -> list[MetricSample]:
        wanted = labels or {}
        return [m for m in self.scenario.metrics
                if m.name == name
                and m.window_start < window.end and m.window_end > window.start
                and all(m.labels.get(k) == v for k, v in wanted.items())]

    # LogQuery
    def logs(self, window: Window, service: str | None = None) -> list[LogLine]:
        return [l for l in self.scenario.logs
                if _inside(l.timestamp, window) and (service is None or l.service == service)]

    # TraceQuery
    def spans(self, window: Window, trace_id: str | None = None) -> list[TraceSpan]:
        # Spans carry no timestamp in the suggested record shape, so the window is not applied.
        return [s for s in self.scenario.spans if trace_id is None or s.trace_id == trace_id]

    # ChangeEvent
    def revisions(self, window: Window, object_name: str | None = None) -> list[ConfigRevision]:
        # Changes before the window matter too (scenario J), so only the end bound applies.
        return [c for c in self.scenario.revisions
                if c.committed_at < window.end and (object_name is None or c.object_name == object_name)]

    def self_heal_enabled(self, repository: str, path: str) -> bool:
        """True if a GitOps controller with self-heal watches this repository (context.controllers).

        Controllers name what they watch in "path", e.g. "infra/mesh", which is the
        repository name in the config revisions.
        """
        for ctrl in self.scenario.controllers():
            watched = str(ctrl.get("path", ""))
            if ctrl.get("self_heal") and watched and (repository == watched or path.startswith(watched)):
                return True
        return False
