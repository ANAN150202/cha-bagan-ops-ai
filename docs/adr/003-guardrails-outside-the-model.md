# 003 Guardrails enforced in code, outside the model

Owner: Jamil. Status: accepted, 5 Dec 2026.

## Context

The agent reads telemetry, logs and commit messages that anyone could have written, and the
model can return broken, invented or manipulated output (scenario Q is a prompt injection;
scenario R replays the organisers' faulty model replies). If the model could decide what is
allowed, one bad reply could approve a rollback or raise its own autonomy. Section 20 requires
the guardrails to sit outside the model.

## Decision

- **The model proposes; code decides.** Every agent step is one JSON object naming one tool.
  `core/safety/agent_guardrails.py` checks it before anything runs, in a fixed order where the
  first failure wins:
  1. **output:** the reply must parse as a JSON object, and every evidence or change id it cites
     must exist in the incident's data;
  2. **tool:** the tool must be on the allowlist and the arguments must match its schema; a
     proposed action must be on the action allowlist (no shell, no raw cluster write);
  3. **policy:** no reply may set an autonomy level or an approval;
  4. **budget:** limits on steps, tool calls, tokens and seconds, and repeated identical plans
     (`config/platform.toml [agent_budget]`, `agent/budget.py`).
  A rejected step is recorded with the layer that rejected it.
- **There are no write tools.** The agent can read evidence, propose an attribution, propose a
  plan, ask the operator one question, or finish. Incident state changes only through the
  lifecycle service and human decisions.
- **Policy comes from code.** `policy_decision()` turns the autonomy level and the kill switch
  into allow, hold or observe for each proposed action. The safety chain
  (`core/safety/guards.py`) then runs ten guards in order, each answering allow, needs approval
  or refuse with a reason; a new guard is a new class added to `GUARDS`, with no change to the
  others.
- **Untrusted text is data.** Commit messages, log lines and uploaded files are scanned for
  instruction-like text (`core/safety/injection.py`), flagged to the operator and never
  followed.
- **People stay in control.** The kill switch drops every incident to observe-only; an explicit
  L0 stays L0 on every path; an approval that times out escalates and never auto-approves; at
  most 20 executed actions an hour; a person can take over a running agent, and a model reply
  that arrives afterwards is discarded.

## Consequences

- Scenario R: each broken reply is rejected by a named layer and the budget stops the run.
  Scenario Q: the injection is flagged and the real cause is still found. Tests:
  `tests/test_agent.py`, `tests/test_safety.py`, `tests/test_checkpoints.py`.
- Swapping the model or the adapter cannot loosen safety, because none of these checks live in
  an adapter.
- The checks are strict, so a correct but sloppy reply (for example one citing an id that does
  not exist) is rejected and costs a step. On repeated failure the agent escalates to a person
  rather than guessing.
- **Not built yet:** a circuit breaker on the model adapter. On a rate limit the LLM adapter
  tries a smaller model once, then the agent falls back to the rules planner and says so in its
  trajectory.
