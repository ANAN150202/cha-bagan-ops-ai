"""R4/R5: safety chain, one class per guard, in order: human recency, emergency pattern,
self-heal ownership, sync window, idempotency, blast radius, prior attempt, autonomy level,
AI review, approval.

Each guard answers ALLOW, NEEDS_APPROVAL or REFUSE for one proposed action, and always says
why. Approval can satisfy a NEEDS_APPROVAL; nothing overrides a REFUSE. To add a guard,
write a new class and put it in GUARDS; the existing guards do not change.

Commit messages and author names are untrusted data: they are only compared against the
configured pattern and lists, never followed as instructions.

Owner: Shihab.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from core.model.config import PlatformConfig
from core.model.incident import (AutonomyLevel, Decision, GuardResult, IdempotencyClass,
                                 LadderLevel, ProposedAction)
from core.model.records import ConfigRevision
from core.safety.ladder import BLAST_SCOPES


@dataclass(frozen=True)
class SafetyContext:
    """Everything the guards need to decide about one action."""

    now: datetime
    target_revision: ConfigRevision | None  # the change the action would undo, if any
    autonomy: AutonomyLevel
    controllers: tuple[dict, ...] = ()  # GitOps controllers and what they watch
    in_sync_window: bool = False
    sync_window_note: str = ""
    approved_by: str | None = None  # named human who approved this exact action
    human_principals: tuple[str, ...] = ()  # declared humans; empty means "use the automation list"
    emergency_pattern: str | None = None  # the scenario's declared pattern; falls back to config
    prior_attempts: tuple[dict, ...] = ()  # remediations already tried on this incident
    extra: dict = field(default_factory=dict)


ALLOW, HOLD, REFUSE = Decision.ALLOW, Decision.NEEDS_APPROVAL, Decision.REFUSE


def _changes_config(action: ProposedAction) -> bool:
    return action.ladder_level is not LadderLevel.ESCALATE


def _fmt(t: datetime | None) -> str:
    return t.strftime("%H:%M UTC") if t else "not recorded"


def is_human(author: str, ctx: SafetyContext, config: PlatformConfig) -> tuple[bool, str]:
    """(is a human principal, the reading we took)."""
    if ctx.human_principals:
        if author in ctx.human_principals:
            return True, f"{author} is a declared human principal"
        return False, f"{author} is not in the declared human principals"
    low = author.lower()
    hit = next((p for p in config.safety.automation_principals if p.lower() in low), None)
    if hit:
        return False, f"{author} looks like an automation account (matches '{hit}')"
    return True, f"{author} is treated as an identified human (a named account, not automation)"


class HumanRecencyGuard:
    name = "human-recency"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        rev = ctx.target_revision
        if rev is None or not _changes_config(action):
            return GuardResult(self.name, ALLOW, "does not undo a recorded change")
        human, reading = is_human(rev.author, ctx, config)
        age = max(0.0, (ctx.now - rev.committed_at).total_seconds() / 60)
        limit = config.safety.human_recency_minutes
        times = (f"committed {_fmt(rev.committed_at)}, merged {_fmt(rev.merged_at)}, "
                 f"synced {_fmt(rev.synced_at)}")
        if not human:
            return GuardResult(self.name, ALLOW, f"{reading}; {times}")
        if age < limit:
            return GuardResult(self.name, HOLD,
                               f"{rev.author} changed {rev.field} {age:.0f} min ago (commit {rev.commit_sha}; "
                               f"{times}). A human change under {limit} min old is proposed for "
                               f"approval, never reverted automatically. Reading: {reading}.")
        return GuardResult(self.name, ALLOW,
                           f"{rev.author}'s change is {age:.0f} min old, outside the {limit}-min window ({times})")


class EmergencyPatternGuard:
    name = "emergency-pattern"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        rev = ctx.target_revision
        if rev is None or not _changes_config(action):
            return GuardResult(self.name, ALLOW, "does not undo a recorded change")
        pattern = ctx.emergency_pattern or config.safety.emergency_pattern
        snippet = rev.message[:90]
        if rev.is_emergency or re.search(pattern, rev.message):
            return GuardResult(self.name, HOLD,
                               f"commit {rev.commit_sha} matches the declared emergency pattern {pattern!r} "
                               f"(\"{snippet}\"). Reverting a declared emergency change needs a human.")
        hint = ""
        if re.search(r"hotfix|urgent|emergency", rev.message, re.IGNORECASE):
            hint = (" The message uses words like 'hotfix', which we treat as a hint about intent, "
                    "not as a declared emergency.")
        return GuardResult(self.name, ALLOW, f"commit {rev.commit_sha} does not match {pattern!r}.{hint}")


class SelfHealGuard:
    name = "self-heal-ownership"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        rev = ctx.target_revision
        if not _changes_config(action):
            return GuardResult(self.name, ALLOW, "changes nothing a controller owns")
        if action.params.get("channel") == "git":
            return GuardResult(self.name, ALLOW, "a Git revert is what the GitOps controller syncs; no conflict")
        for c in ctx.controllers:
            watched = str(c.get("path", ""))
            if not (c.get("self_heal") and watched and rev is not None):
                continue
            if rev.repository == watched or rev.repository.startswith(watched) or rev.path.startswith(watched):
                backoff = c.get("self_heal_backoff_seconds")
                extra = f", backing off {backoff} s" if backoff else ""
                return GuardResult(self.name, REFUSE,
                                   f"{c.get('name')} (app {c.get('app')}) has self-heal on {watched} and reverts "
                                   f"out-of-band changes within {c.get('revert_within_seconds', '?')} s{extra}. "
                                   f"Applying {action.target} directly would be undone and the errors would flap. "
                                   f"Refused: two controllers would contend for the same object. Escalate, "
                                   f"or revert the commit in Git so {c.get('name')} applies it.")
        return GuardResult(self.name, ALLOW, "no self-healing controller watches this object")


class SyncWindowGuard:
    name = "sync-window"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        if not _changes_config(action):
            return GuardResult(self.name, ALLOW, "not a configuration change")
        if ctx.in_sync_window:
            return GuardResult(self.name, HOLD, ctx.sync_window_note or "a deny sync window is active")
        return GuardResult(self.name, ALLOW, "no deny sync window is active")


class IdempotencyGuard:
    name = "idempotency"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        if not action.reversibility_note:
            return GuardResult(self.name, REFUSE, "the action has no reversibility assessment")
        if action.idempotency_class is not IdempotencyClass.IDEMPOTENT or not action.reversible:
            return GuardResult(self.name, HOLD,
                               f"{action.idempotency_class.value}, "
                               f"{'reversible' if action.reversible else 'not reversible'}: "
                               f"needs approval ({action.reversibility_note})")
        return GuardResult(self.name, ALLOW, f"idempotent and reversible: {action.reversibility_note}")


class BlastRadiusGuard:
    name = "blast-radius"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        limit = config.safety.auto_max_blast_scope
        scope = action.blast_scope
        if BLAST_SCOPES.index(scope) > BLAST_SCOPES.index(limit):
            return GuardResult(self.name, HOLD,
                               f"blast scope '{scope}' is wider than '{limit}' allowed without approval "
                               f"({action.blast_radius})")
        return GuardResult(self.name, ALLOW, f"blast scope '{scope}' within '{limit}': {action.blast_radius}")


class PriorAttemptGuard:
    """Added after the original eight: refuses to repeat a remediation that already failed."""

    name = "prior-attempt"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        for a in ctx.prior_attempts:
            same_value = a.get("applied_value") is None or str(a.get("applied_value")) == str(action.params.get("to"))
            if a.get("action") == action.action and a.get("target") == action.target and same_value:
                return GuardResult(self.name, REFUSE,
                                   f"{action.action} on {action.target} was already tried at {a.get('at')}"
                                   f" and did not restore the indicator ({a.get('note', 'no recovery')}). "
                                   f"Repeating it would loop; escalate with the evidence instead.")
        return GuardResult(self.name, ALLOW, "not tried before on this incident")


class AutonomyGuard:
    name = "autonomy-level"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        level = ctx.autonomy
        if action.ladder_level is LadderLevel.ESCALATE:
            return GuardResult(self.name, ALLOW, "escalating to a human is always allowed")
        if level is AutonomyLevel.L3_ACT_WITHIN_GUARDRAILS:
            if action.action in config.safety.auto_allowlist:
                return GuardResult(self.name, ALLOW, f"L3: '{action.action}' is on the allowlist")
            return GuardResult(self.name, HOLD, f"L3: '{action.action}' is not on the allowlist")
        reason = {
            AutonomyLevel.L0_OBSERVE: "L0 observe (kill switch): nothing runs automatically",
            AutonomyLevel.L1_SUGGEST: "L1 suggest: a human confirms every action",
            AutonomyLevel.L2_ACT_WITH_APPROVAL: "L2: runs only after a named human approves this exact action",
        }[level]
        return GuardResult(self.name, HOLD, reason)


class AiReviewGuard:
    """The AI's reading of the evidence, as a guard. It can only add caution: it holds a config
    change when the model reads it as a deliberate mitigation, disagrees with the rules about the
    failure, or could not give a checked answer. It never refuses and never allows on its own;
    a named human's approval clears its hold like any other.

    The review comes from the API (ctx.extra["ai_review"]), already checked by the guardrails.
    """

    name = "ai-review"
    REVIEW_FIELDS = ("failure_mode", "caller", "callee")

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        if not _changes_config(action):
            return GuardResult(self.name, ALLOW, "escalating to a human needs no AI review")
        r = ctx.extra.get("ai_review")
        if not r:
            return GuardResult(self.name, ALLOW, "no AI review attached to this decision")
        who = r.get("source", "model")
        if r.get("status") == "rejected":
            return GuardResult(self.name, HOLD, f"the AI answer was rejected by the {r.get('guardrail')} guardrail; "
                                                "a person reviews the evidence before any change")
        if r.get("status") == "unavailable":
            return GuardResult(self.name, HOLD, "the AI was unavailable "
                                                f"({'; '.join(r.get('problems', [])) or 'no answer'}); "
                                                "a person reviews the evidence before any change")
        by = f" (as corrected by {r['corrected_by']})" if r.get("corrected_by") else ""
        intent, why = r.get("intent"), r.get("intent_reason", "")
        if intent == "deliberate_mitigation":
            return GuardResult(self.name, HOLD, f"the AI reads this change as a deliberate mitigation{by}: {why} "
                                                "Undoing it could make things worse, so a person decides.")
        review = [d for d in r.get("disagreements", []) if d.get("field") in self.REVIEW_FIELDS]
        if review:
            fields = ", ".join(f"{d['field']} (AI: {d['ai']}, rules: {d['rules']})" for d in review)
            return GuardResult(self.name, HOLD, f"the AI and the rules disagree on {fields}; manual review")
        label = {"mistake": "a mistake", "unclear": "unclear"}.get(intent, str(intent))
        return GuardResult(self.name, ALLOW, f"the AI ({who}) reads this change as {label}{by} and agrees "
                                             f"with the rules on the failure: {why}")


class ApprovalGuard:
    name = "approval"

    def check(self, action, ctx: SafetyContext, config: PlatformConfig, so_far) -> GuardResult:
        if any(r.decision is REFUSE for r in so_far):
            return GuardResult(self.name, REFUSE, "an earlier guard refused; approval cannot override a refusal")
        if not any(r.decision is HOLD for r in so_far):
            return GuardResult(self.name, ALLOW, "no guard asked for approval")
        if ctx.approved_by:
            return GuardResult(self.name, ALLOW, f"approved by {ctx.approved_by}")
        return GuardResult(self.name, HOLD, "waiting for a named human to approve this exact action")


GUARDS = [
    HumanRecencyGuard(),
    EmergencyPatternGuard(),
    SelfHealGuard(),
    SyncWindowGuard(),
    IdempotencyGuard(),
    BlastRadiusGuard(),
    PriorAttemptGuard(),
    AutonomyGuard(),
    AiReviewGuard(),
    ApprovalGuard(),
]
