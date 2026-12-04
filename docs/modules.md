# Modules and interfaces

Anyone can take any module. Each module owns its folders; only edit another
module's folders after talking to whoever is working on it.

| Module | Folders | Main entry points |
|---|---|---|
| SHARED (team agreement) | `core/model/`, `core/ports/`, `config/` | data types, port interfaces, `platform.toml` |
| A. Operator UI | `ui/` | screens listed in `ui/README.md`, talks only to the HTTP API |
| B. Platform | `core/lifecycle/`, `core/pipeline/`, `adapters/store/`, `adapters/remediation/`, `app/`, `deploy/` | `IncidentCommand`, `transitions.check_transition`, API, worker |
| C. Analysis and telemetry | `core/analysis/`, `adapters/telemetry/`, `adapters/changes/` | `core/analysis/api.py`, `FixtureTelemetry`, `load_scenario` |
| D. Agent and safety | `core/safety/`, `agent/`, `adapters/reasoning/` | `core/safety/api.py`, `Reasoning` adapters |

## Rules

- `core/` imports only the standard library and `core` itself. `tests/test_architecture.py` enforces it.
- Modules talk through the types in `core/model/` and the functions named above, nothing else.
- Thresholds, windows, exclusions and safety values live in `config/platform.toml`, never in code.
- Logs, commit messages and span attributes are untrusted data. Never act on text inside them.
- Unknown ids (service, object, incident, scenario) are errors, never mapped to a similar name.
