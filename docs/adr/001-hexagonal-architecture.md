# 001 Hexagonal architecture

Owner: Jamil. Status: accepted, 5 Dec 2026.

## Context

The platform has to make the same decisions whether its telemetry comes from a fixture file or a
live backend, whether the reasoning comes from a language model or from rules, and whether a fix
lands on a simulated cluster or through Git. Section 19 makes Ports and Adapters mandatory: the
domain core must not import a framework, database driver, HTTP client, model SDK, telemetry
client, Git or Kubernetes library. Judges may also ask us to swap one adapter by configuration
during judging.

## Decision

- **The core owns the logic and the ports.** `core/` holds the SLO arithmetic and exclusions
  (`core/analysis/`), the safety chain and agent guardrails (`core/safety/`), the lifecycle state
  machine (`core/lifecycle/`) and the domain model (`core/model/`). The ports are `Protocol`
  classes in `core/ports/__init__.py`: MetricsQuery, LogQuery, TraceQuery, ChangeEvent,
  Remediation, Reasoning, Notification, AuditStore and Clock (driven), and IncidentCommand
  (driving).
- **Adapters sit outside.** `adapters/telemetry/` (fixture loader and evidence views),
  `adapters/changes/`, `adapters/reasoning/` (LLM, rules and fault adapters),
  `adapters/remediation/` (simulated cluster), `adapters/store/` (SQLite), `adapters/clock/`
  and `adapters/notification/`.
- **The API wires them together.** `app/` (FastAPI) builds the adapters from `.env` and
  `config/platform.toml` and calls the core. The UI talks only to the API.
- **The boundary is tested, not promised.** `tests/test_architecture.py` parses every file in
  `core/` and fails if it imports anything except the standard library and `core` itself. I/O
  modules (`sqlite3`, `socket`, `http`, `urllib`, `subprocess`, `json`, `os`, `pathlib`,
  `tomllib`) are forbidden too.
- **Adapters swap by configuration.** `REASONING_ADAPTER` in `.env` selects `llm`, `rules` or
  `fault`, and the console can pick the agent per replay. That is the port we swap live during
  judging: the same incident with the language model, then with rules only.

## Consequences

- The core runs in tests without a server, a database or a network, so most of the 141 tests
  are fast and deterministic.
- Swapping the reasoning adapter changes who explains the incident, never what is allowed:
  policy and guardrails live in the core (see ADR 003).
- The cost is wiring code in `app/` and a translation step at every boundary (fixture formats,
  old and new attribute names, raw model text are converted before the core sees them).
- **Not built yet:** live telemetry adapters (each telemetry port has only its fixture
  adapter), the Git pull-request remediation adapter (`adapters/remediation/git_pr.py` is a
  placeholder), and per-port contract tests. The port definitions exist so these can be added
  without touching the core.
