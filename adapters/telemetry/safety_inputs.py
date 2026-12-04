"""Reads what the safety chain needs from a loaded fixture: decision time, GitOps
controllers, declared human principals, emergency pattern, sync windows and earlier
remediation attempts. The core guards never see the fixture format, only SafetyContext.

Owner: Shihab.
"""

from __future__ import annotations

from datetime import datetime

from adapters.telemetry.fixture_loader import Scenario
from core.model.config import PlatformConfig
from core.model.incident import Attribution, AutonomyLevel, FailureMode
from core.model.records import ConfigRevision
from core.safety.guards import SafetyContext


def decision_time(s: Scenario) -> datetime:
    """When the platform decides: context.decision_time if given, else the end of the window."""
    raw = s.context.get("decision_time")
    return datetime.fromisoformat(raw) if raw else s.window.end


def safety_context(s: Scenario, revision: ConfigRevision | None, config: PlatformConfig,
                   autonomy: int | None = None, approved_by: str | None = None,
                   ai_review: dict | None = None) -> SafetyContext:
    ctx = s.context
    windows = [w for w in ctx.get("sync_windows", []) if w.get("kind") == "deny" and w.get("active_at_end")]
    note = ""
    if windows:
        w = windows[0]
        note = (f"deny sync window on {', '.join(w.get('applications', []))} ({w.get('controller')}, "
                f"{w.get('schedule')} for {w.get('duration')}): a change will not sync until it ends")
    attempt = ctx.get("remediation_attempt")
    return SafetyContext(
        now=decision_time(s),
        target_revision=revision,
        autonomy=AutonomyLevel(config.safety.default_autonomy if autonomy is None else autonomy),
        controllers=tuple(s.controllers()),
        in_sync_window=bool(windows),
        sync_window_note=note,
        approved_by=approved_by,
        human_principals=tuple(ctx.get("human_principals", [])),
        emergency_pattern=ctx.get("declared_emergency_pattern"),
        prior_attempts=(attempt,) if isinstance(attempt, dict) else (),
        extra={"ai_review": ai_review} if ai_review is not None else {},
    )


def latest_change(s: Scenario) -> ConfigRevision | None:
    """Stand-in until R2 attribution lands: the most recent revision before the decision.

    Ties (one commit touching two fields) keep the first listed revision.
    """
    now = decision_time(s)
    before = [r for r in s.revisions if r.committed_at <= now]
    if not before:
        return None
    newest = max(r.committed_at for r in before)
    return next(r for r in before if r.committed_at == newest)


def revision_for(s: Scenario, attribution: Attribution) -> ConfigRevision | None:
    """The recorded revision an attribution points at (same commit and field), if any."""
    if attribution.declined and attribution.change_event is None:
        return None
    return next((r for r in s.revisions if r.commit_sha == attribution.change_event
                 and r.field == attribution.field), None)


def attribution_from(revision: ConfigRevision | None,
                     mode: FailureMode = FailureMode.UNKNOWN) -> Attribution:
    if revision is None:
        return Attribution(declined=True, failure_mode=mode, narrative="no change found before the decision")
    return Attribution(
        declined=False,
        failure_mode=mode,
        object_kind=revision.object_kind,
        object_name=revision.object_name,
        field=revision.field,
        previous_value=revision.previous_value,
        current_value=revision.current_value,
        change_event=revision.commit_sha,
    )
