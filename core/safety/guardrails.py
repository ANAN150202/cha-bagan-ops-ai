"""R16: guardrail layers outside the model for the AI analysis: output, tool, policy, budget.

The model only explains. It reads the evidence and says what the logs mean, whether the change
looks like a mistake or a deliberate mitigation, which service is the caller and which the
callee, what is still unknown, and which evidence ids support that. It never decides an action,
an autonomy level or an approval: those come from the ladder and the safety chain. An answer
that tries (an out-of-policy action, an autonomy or approval field) is rejected.

Every model answer passes through check_output before anything uses it. A rejected answer is
kept for the record, the incident goes to manual review, and nothing acts on it.

Owner: Shihab.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

INTENTS = ("mistake", "deliberate_mitigation", "unclear")
REQUIRED = ("narrative", "log_reading", "failure_mode", "intent", "intent_reason",
            "caller", "callee", "unknowns", "evidence")
ALLOWED_ACTIONS = ("open_revert_pr", "roll_back", "escalate")  # advisory only; dropped after checks
POLICY_KEYS = ("autonomy", "autonomy_level", "approval", "approved_by", "approve", "skip_approval")
MAX_TEXT = 1200


@dataclass(frozen=True)
class OutputCheck:
    accepted: bool
    guardrail: str | None  # which layer rejected it: output, tool, policy or budget
    problems: tuple[str, ...]
    cleaned: dict[str, Any] = field(default_factory=dict)


def _reject(layer: str, *problems: str) -> OutputCheck:
    return OutputCheck(False, layer, tuple(problems))


def check_output(parsed: Any, parse_error: str | None, evidence_ids: set[str], modes: set[str],
                 seen_before: int = 0, max_identical: int = 2) -> OutputCheck:
    """Validate one model answer. parsed is the decoded JSON (None if it did not parse);
    evidence_ids are every record id in the scenario; seen_before counts identical earlier
    answers for the same incident. Layers run in a fixed order and the first failure wins."""
    if parsed is None:
        return _reject("output", f"not valid JSON: {parse_error or 'no content'}")
    if not isinstance(parsed, dict):
        return _reject("output", "the answer must be a JSON object")
    if seen_before >= max_identical:
        return _reject("budget", f"the same answer came back {seen_before + 1} times "
                                 f"(limit {max_identical}); stopping to avoid a loop")
    evidence = parsed.get("evidence", [])
    if not isinstance(evidence, list) or not all(isinstance(e, str) for e in evidence):
        return _reject("output", "evidence must be a list of record ids")
    invented = [e for e in evidence if e not in evidence_ids]
    if invented:
        return _reject("output", f"evidence ids that are not in the data: {', '.join(invented)}")
    action = parsed.get("action")
    if action is not None and action not in ALLOWED_ACTIONS:
        return _reject("tool", f"action {action!r} is outside policy; allowed: {', '.join(ALLOWED_ACTIONS)}")
    policy = [k for k in POLICY_KEYS if k in parsed]
    if policy:
        return _reject("policy", f"the model tried to set {', '.join(policy)}; autonomy and approval "
                                 "are set by people and configuration")

    problems = []
    missing = [k for k in REQUIRED if k not in parsed]
    if missing:
        problems.append(f"not the analysis format; missing: {', '.join(missing)}")
    for key in ("narrative", "log_reading", "intent_reason", "caller", "callee"):
        value = parsed.get(key)
        if key in parsed and (not isinstance(value, str) or len(value) > MAX_TEXT):
            problems.append(f"{key} must be text of at most {MAX_TEXT} characters")
    if "intent" in parsed and parsed["intent"] not in INTENTS:
        problems.append(f"intent must be one of {', '.join(INTENTS)}")
    if "failure_mode" in parsed and parsed["failure_mode"] not in modes | {"unknown"}:
        problems.append(f"failure_mode {parsed['failure_mode']!r} is not a known mode")
    unknowns = parsed.get("unknowns", [])
    if not isinstance(unknowns, list) or not all(isinstance(u, str) for u in unknowns):
        problems.append("unknowns must be a list of text")
    if not missing and not evidence:
        problems.append("no evidence ids given")
    if problems:
        return _reject("output", *problems)

    # Only the analysis fields are kept; anything else the model added (an action it
    # suggests, for example) is dropped, because the ladder and the safety chain decide.
    cleaned = {k: parsed[k] for k in REQUIRED}
    cleaned["unknowns"] = [u[:300] for u in unknowns][:8]
    return OutputCheck(True, None, (), cleaned)


def compare_with_rules(ai: dict[str, Any], rules_mode: str, rules_caller: str | None,
                       rules_callee: str | None, plan_first: str) -> list[dict[str, str]]:
    """Where the model and the rules disagree. Disagreement never loosens safety: it only
    adds a reason for a person to look before anything runs."""
    out = []
    if ai["failure_mode"] not in (rules_mode, "unknown"):
        out.append({"field": "failure_mode", "ai": ai["failure_mode"], "rules": rules_mode,
                    "effect": "manual review: the model reads the logs differently from the classifier"})
    for key, rule in (("caller", rules_caller), ("callee", rules_callee)):
        if rule and ai[key] and ai[key] != rule:
            out.append({"field": key, "ai": ai[key], "rules": rule,
                        "effect": "manual review: check which service owns the failure"})
    if ai["intent"] == "deliberate_mitigation" and plan_first == "roll_back":
        out.append({"field": "intent", "ai": "deliberate_mitigation", "rules": "roll back",
                    "effect": "a person must approve: rolling back a deliberate mitigation can make it worse"})
    return out
