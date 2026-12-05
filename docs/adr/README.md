# Architecture decision records

One file per decision: `NNN-short-title.md` with Context, Decision, Consequences.
Section 19 asks for five, including how remediation avoids fighting the GitOps
controller and how guardrails are enforced outside the model.

| ADR | Decision |
|---|---|
| [001](001-hexagonal-architecture.md) | Hexagonal architecture: the core owns the ports, adapters swap by configuration |
| [002](002-gitops-safe-remediation.md) | Remediation never fights the GitOps controller |
| [003](003-guardrails-outside-the-model.md) | Guardrails are enforced in code, outside the model |
| [004](004-event-log-and-idempotency.md) | Append-only event log and idempotency keys |
| [005](005-fixture-reading-and-sqlite.md) | Corrected fixture reading by default, SQLite storage |

The container diagram is in [../c4.md](../c4.md).
