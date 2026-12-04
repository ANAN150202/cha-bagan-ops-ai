"""Ports: the interfaces the core uses to reach the outside world (Section 19).

The core depends only on these. Adapters in adapters/ implement them, and the
app picks which adapter to use from configuration, so one can be swapped
without touching the core.

Driven ports (core calls out): MetricsQuery, LogQuery, TraceQuery, ChangeEvent,
Remediation, Reasoning, Notification, AuditStore, Clock.
Driving port (outside calls in): IncidentCommand, used by the API and UI.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from core.model.incident import (
    Attribution,
    HistoryEvent,
    Incident,
    Plan,
    ProposedAction,
    Window,
)
from core.model.records import (
    ConfigRevision,
    LogLine,
    MetricSample,
    RequestObservation,
    TraceSpan,
)


# ---------- Telemetry and change history ----------

class MetricsQuery(Protocol):
    def requests(self, window: Window, service: str | None = None) -> list[RequestObservation]: ...

    def series(self, name: str, window: Window, labels: dict[str, str] | None = None) -> list[MetricSample]: ...


class LogQuery(Protocol):
    def logs(self, window: Window, service: str | None = None) -> list[LogLine]: ...


class TraceQuery(Protocol):
    def spans(self, window: Window, trace_id: str | None = None) -> list[TraceSpan]: ...


class ChangeEvent(Protocol):
    def revisions(self, window: Window, object_name: str | None = None) -> list[ConfigRevision]: ...

    def self_heal_enabled(self, repository: str, path: str) -> bool: ...


# ---------- Acting ----------

class Remediation(Protocol):
    def apply(self, action: ProposedAction, idempotency_key: str, dry_run: bool = False) -> dict[str, Any]:
        """Apply the action once. Replaying the same key returns the original outcome."""
        ...

    def undo(self, action: ProposedAction, idempotency_key: str) -> dict[str, Any]: ...


class Reasoning(Protocol):
    """The AI steps. Implementations: LLM, deterministic rules, and fault replay.

    Inputs are untrusted. Outputs are validated outside this port before use.
    """

    def classify_logs(self, lines: list[LogLine]) -> dict[str, Any]: ...

    def judge_change_intent(self, revision: ConfigRevision) -> dict[str, Any]: ...

    def correlate_trace(self, spans: list[TraceSpan], candidates: list[str]) -> dict[str, Any]: ...

    def write_narrative(self, incident: Incident, attribution: Attribution) -> dict[str, Any]: ...


class Notification(Protocol):
    def notify(self, role: str, subject: str, body: str) -> None: ...


# ---------- State ----------

class AuditStore(Protocol):
    """Append-only event log plus the incident records built from it."""

    def append(self, event: HistoryEvent) -> None: ...

    def history(self, entity_id: str) -> list[HistoryEvent]: ...

    def save_incident(self, incident: Incident) -> None: ...

    def get_incident(self, incident_id: str) -> Incident | None: ...

    def list_incidents(self) -> list[Incident]: ...

    def seen_key(self, idempotency_key: str) -> dict[str, Any] | None:
        """Return the stored outcome if this key was already applied."""
        ...

    def record_key(self, idempotency_key: str, outcome: dict[str, Any]) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime:
        """Current time, timezone-aware UTC. Replay mode uses the fixture's clock."""
        ...


# ---------- Driving port ----------

class IncidentCommand(Protocol):
    """Everything an operator or the API can ask the platform to do."""

    def replay_scenario(self, scenario_id: str) -> list[str]: ...

    def confirm_attribution(self, incident_id: str, actor: str, correction: dict[str, Any] | None = None) -> Incident: ...

    def decline_attribution(self, incident_id: str, actor: str, reason: str) -> Incident: ...

    def propose_plan(self, incident_id: str, actor: str) -> Plan: ...

    def decide_approval(self, incident_id: str, action_id: str, actor: str, approve: bool, reason: str) -> Incident: ...

    def execute_action(self, incident_id: str, action_id: str, actor: str, idempotency_key: str) -> dict[str, Any]: ...

    def verify(self, incident_id: str, actor: str) -> Incident: ...

    def close(self, incident_id: str, actor: str, note: str) -> Incident: ...

    def set_autonomy(self, level: int, actor: str) -> None: ...

    def kill_switch(self, actor: str) -> None: ...
