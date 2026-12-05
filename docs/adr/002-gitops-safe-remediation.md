# 002 Remediation that does not fight the GitOps controller

Owner: Jamil. Status: accepted, 5 Dec 2026.

## Context

The mesh configuration is managed by a GitOps controller (Argo CD or Flux) with self-heal on.
A change applied directly to the cluster, out of band, is reverted by the controller within
seconds, because Git still says the old value. If the platform then applies its fix again, two
controllers fight over one object: the errors flap and the error budget burns faster than
before (Section 2, scenario G). Sync windows can also forbid changes for a period, and a
recent human change or a declared emergency commit must not be undone automatically.

## Decision

- **Every action passes the safety chain before it runs** (`core/safety/guards.py`, see ADR
  003). Four guards in it exist for GitOps:
  - **self-heal-ownership:** if a controller with self-heal watches the repository or path of
    the object, a direct cluster change is **refused**, naming the controller and how fast it
    reverts. The refusal says what to do instead: escalate, or revert the commit in Git so the
    controller applies it. An action whose channel is Git is allowed, because a Git revert is
    exactly what the controller syncs.
  - **sync-window:** an active deny sync window holds any configuration change for approval.
  - **human-recency:** a change a human made within the last 30 minutes is not rolled back
    without a named approver.
  - **emergency-pattern:** a commit whose message matches `^EMERGENCY-` is never auto-reverted.
- **Controllers, sync windows and principals come from data**, not code: the scenario context
  supplies them (`adapters/telemetry/safety_inputs.py`), and thresholds come from
  `config/platform.toml [safety]`.
- **A refusal is final.** Approval can satisfy a hold, but nothing overrides a refusal. When the
  rollback is refused, the plan's last step is escalation to the owning team with the evidence.
- **No loops.** The prior-attempt guard refuses an action that already failed on this incident
  (scenario H), and verification records "cause removed" and "symptom resolved" separately, so
  a fix that removed the cause without clearing the symptom is held, not repeated.

## Consequences

- Scenario G shows the result: the platform refuses to roll back because Argo CD would revert
  it, and escalates instead. The operator sees the guard's name and reason.
- The platform never contends with the controller, at the cost of doing less on its own: where
  only a direct change would help, it escalates.
- **Not built yet (R11):** the Git pull-request path. Today the planned rollback uses the
  cluster channel, which the self-heal guard refuses wherever a controller watches. The intended
  design is a saga: open a revert pull request, wait for approval and CI, let the controller sync
  it, verify, and compensate in reverse on failure. `adapters/remediation/git_pr.py` and
  `core/lifecycle/saga.py` are placeholders for it.
