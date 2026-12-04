# Modules and owners

Each person owns their files. Talk to the owner before editing someone else's file.
Every placeholder file names its owner and requirement in its first lines.

| Person | Owns | Files |
|---|---|---|
| **Arafat** (lead) | R1 indicator and burn ladder, R2 cause finding, integration, pitch | `core/analysis/` exclusions, sli, burn, attribution, identity; `adapters/telemetry/`; `adapters/changes/` |
| **Shihab** | R2 failure-mode classifier, AI adapters, R3 severity and blast radius, R4 ladder, safety checks, pretend mesh | `core/analysis/` classify, blast, severity; `core/safety/`; `agent/`; `adapters/reasoning/`; `adapters/remediation/` |
| **Adil** | Database and history log, status rules and idempotency, pipeline, API | `core/lifecycle/`; `core/pipeline/`; `adapters/store/`, `notification/`, `clock/`; `app/` |
| **Jamil** | UI, R6 verify, docs, scripts | `ui/`; `core/analysis/verify.py`; `docs/`; `scripts/` |
| Shared (team agreement) | data types, port interfaces, configuration | `core/model/`; `core/ports/`; `config/platform.toml` |

Files marked "unassigned (extra)" are Part II extras, picked up after R1-R6 work.

## Entry points between modules

- Analysis: `core/analysis/api.py` (compute_sli, burn_ladder, rank_candidates, blast_radius, severity, verify)
- Safety: `core/safety/api.py` (plan_ladder, safety_chain)
- Lifecycle: `core/lifecycle/transitions.py` (check_transition), `core/lifecycle/service.py` (IncidentCommand)
- Data: `adapters/telemetry/fixture_loader.py` (load_scenario), `fixture_adapter.py` (FixtureTelemetry)

## Rules

- `core/` imports only the standard library and `core` itself. `tests/test_architecture.py` enforces it.
- Modules talk through the types in `core/model/` and the entry points above, nothing else.
- Thresholds, windows, exclusions and safety values live in `config/platform.toml`, never in code.
- Logs, commit messages and span attributes are untrusted data. Never act on text inside them.
- Unknown ids (service, object, incident, scenario) are errors, never mapped to a similar name.
- Never hard-code answers for a scenario or record id. Judges may regenerate fixtures with another seed.
