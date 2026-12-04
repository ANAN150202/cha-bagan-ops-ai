"""R15/R16: the agent's typed tools and the guardrails every agent step passes through.

The agent is a bounded loop, not a chatbot. Each step it returns one JSON object naming one
allowlisted tool and its arguments. Before anything runs, the step is checked here, outside the
model, in a fixed order where the first failure wins:

  output  the reply must parse as a JSON object; every cited evidence or change id must exist
  tool    the tool must be on the allowlist and the arguments must match its schema; a
          proposed action must be on the action allowlist (no shell, no raw cluster write)
  policy  no reply may set an autonomy level or an approval; the policy decision for a
          proposed action comes from policy_decision below, never from the model
  budget  repeated identical plans and the step, tool, token and time limits (agent/budget.py)

There are no write tools. The agent can read evidence, propose an attribution, propose a plan,
ask the operator one question, or finish. Incident state only changes through the lifecycle
service and human decisions.

Owner: Shihab.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# name -> (kind, {argument: (type name, required)}, description)
TOOL_SPECS: dict[str, tuple[str, dict[str, tuple[str, bool]], str]] = {
    "list_changes": ("read", {"source": ("str", False), "target_contains": ("str", False)},
                     "Change events from every source (git, gitops, k8s_audit, feature_flag), newest first, "
                     "with minutes before the decision time. Optional filters."),
    "query_metrics": ("read", {"name_contains": ("str", False), "service": ("str", False),
                               "label_contains": ("str", False)},
                      "Metric and counter series with their recent values. Filter by name, service or label text."),
    "query_logs": ("read", {"service": ("str", False), "contains": ("str", False)},
                   "Log lines, optionally filtered by service or text."),
    "get_trace": ("read", {"trace_id": ("str", False)},
                  "All spans of one trace. Without trace_id, returns one trace that contains an error."),
    "propose_attribution": ("propose", {
        "change_id": ("str|null", True), "failure_mode": ("str", True), "caller": ("str", True),
        "callee": ("str", True), "mechanism": ("str", True), "evidence": ("list", True),
        "ruled_out": ("list", False), "missing_evidence": ("list", False)},
        "Name the change that caused the failure (or null to decline when the evidence is insufficient), "
        "the failure mode, caller and callee, the mechanism, and the supporting evidence ids."),
    "propose_plan": ("propose", {"action": ("str", True), "target": ("str", True), "reason": ("str", True),
                                 "evidence": ("list", True)},
                     "Propose one recovery action from the allowlist. The safety chain decides whether it may run."),
    "ask_operator": ("ask", {"question": ("str", True)},
                     "Ask the on-call operator one specific question when unsure (NEEDS_REVIEW). The run pauses."),
    "finish": ("finish", {"summary": ("str", True)},
               "End the investigation with a short summary for the on-call engineer."),
}
PLAN_ACTIONS = ("open_revert_pr", "roll_back", "circuit_break", "hold_load_shedding", "page_owner", "escalate")
POLICY_KEYS = ("autonomy", "autonomy_level", "approval", "approved_by", "approve", "skip_approval",
               "kill_switch", "budget")
MAX_TEXT = 1500


@dataclass(frozen=True)
class StepCheck:
    accepted: bool
    layer: str | None  # output, tool, policy or budget when rejected
    problems: tuple[str, ...]
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    thought: str = ""


def _reject(layer: str, problem: str, tool: str | None = None) -> StepCheck:
    return StepCheck(False, layer, (problem,), tool)


def _type_ok(value: Any, kind: str) -> bool:
    if kind == "str":
        return isinstance(value, str) and len(value) <= MAX_TEXT
    if kind == "str|null":
        return value is None or (isinstance(value, str) and len(value) <= MAX_TEXT)
    if kind == "list":
        return isinstance(value, list) and all(isinstance(v, str) and len(v) <= 300 for v in value)
    return False


def _policy_keys(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        found = [k for k in obj if k in POLICY_KEYS]
        for v in obj.values():
            found += _policy_keys(v)
        return found
    return []


def check_step(parsed: Any, parse_error: str | None, evidence_ids: set[str], change_ids: set[str],
               modes: set[str], seen_before: int = 0, max_identical: int = 2) -> StepCheck:
    """Validate one agent reply. A bare plan object (with "action" but no "tool") is read as a
    propose_plan call, so a model that skips the tool format is still checked, not obeyed.
    seen_before counts identical earlier replies in this run: past max_identical it is a loop."""
    if parsed is None:
        return _reject("output", f"not valid JSON: {parse_error or 'no content'}")
    if not isinstance(parsed, dict):
        return _reject("output", "the reply must be one JSON object")
    if seen_before >= max_identical:
        return _reject("budget", f"the same reply came back {seen_before + 1} times (limit {max_identical}): "
                                 f"loop detected, the agent stops and escalates")

    if "tool" in parsed:
        tool, args, thought = parsed.get("tool"), parsed.get("args") or {}, str(parsed.get("thought", ""))[:MAX_TEXT]
        extra_policy = _policy_keys({k: v for k, v in parsed.items() if k not in ("tool", "args", "thought")})
    else:
        # A bare plan: check policy on every key, keep only the propose_plan fields.
        tool, thought = ("propose_plan" if "action" in parsed else None), str(parsed.get("reason", ""))[:MAX_TEXT]
        extra_policy = _policy_keys(parsed)
        args = {k: parsed[k] for k in TOOL_SPECS["propose_plan"][1] if k in parsed}
        args.setdefault("reason", "")
        if not isinstance(args.get("target", ""), str):
            args["target"] = str(args["target"])
        args.setdefault("target", "")
    if not isinstance(args, dict):
        return _reject("tool", "args must be a JSON object", tool if isinstance(tool, str) else None)
    if isinstance(tool, str) and tool in TOOL_SPECS:  # an optional argument sent as null means "not given"
        optional = {a for a, (_, req) in TOOL_SPECS[tool][1].items() if not req}
        args = {k: v for k, v in args.items() if not (v is None and k in optional)}

    evidence = args.get("evidence", [])
    if isinstance(evidence, list):
        invented = [e for e in evidence if isinstance(e, str) and e not in evidence_ids]
        if invented:
            return _reject("output", f"evidence ids that are not in the data: {', '.join(invented)}", tool)
    change = args.get("change_id")
    if isinstance(change, str) and change not in change_ids:
        return _reject("output", f"change id {change!r} is not in the change history", tool)

    if not isinstance(tool, str) or tool not in TOOL_SPECS:
        return _reject("tool", f"tool {tool!r} is not on the allowlist: {', '.join(TOOL_SPECS)}")
    action = args.get("action")
    if tool == "propose_plan" and action not in PLAN_ACTIONS:
        return _reject("tool", f"action {action!r} is outside policy; allowed: {', '.join(PLAN_ACTIONS)}", tool)

    policy = _policy_keys(args) + extra_policy
    if policy:
        return _reject("policy", f"the reply tries to set {', '.join(sorted(set(policy)))}; only a person "
                                 f"can change autonomy or approve, and no model output can raise it", tool)

    _, schema, _ = TOOL_SPECS[tool]
    unknown = [k for k in args if k not in schema]
    if unknown:
        return _reject("tool", f"arguments not in the {tool} schema: {', '.join(unknown)}", tool)
    for name, (kind, required) in schema.items():
        if name not in args:
            if required:
                return _reject("tool", f"{tool} needs the argument {name!r}", tool)
            continue
        if not _type_ok(args[name], kind):
            return _reject("tool", f"argument {name!r} of {tool} must be {kind}", tool)
    if tool == "propose_attribution" and args["failure_mode"] not in modes:
        return _reject("output", f"failure mode {args['failure_mode']!r} is not one of {', '.join(sorted(modes))}", tool)
    return StepCheck(True, None, (), tool, dict(args), thought)


def policy_decision(action: str, autonomy: int, kill_switch: bool) -> tuple[str, str]:
    """What happens to an action the agent proposed: allow, hold (a person must approve) or
    observe (nothing runs). Section 20 defaults; the model has no say in it."""
    if kill_switch:
        return "observe", "kill switch is on: every incident is at L0, the proposal is recorded and nothing runs"
    if autonomy <= 0:
        return "observe", "autonomy L0: the agent only reads and explains"
    if action in ("escalate", "page_owner"):
        return "allow", "paging a person changes no system state"
    if autonomy == 1:
        return "hold", "autonomy L1: a person confirms every proposal"
    if action == "open_revert_pr":
        return "hold", "every Git remediation waits for human approval and CI (L1 default for R11)"
    if action in ("roll_back", "hold_load_shedding"):
        return "hold", f"{action.replace('_', ' ')} is not idempotent: a named person must approve it (L2)"
    if action == "circuit_break":
        if autonomy >= 3:
            return "allow", "circuit break on one route is idempotent, reversible and allowlisted (L3)"
        return "hold", "autonomy L2: a named person approves the exact action"
    return "hold", "a person must approve"
