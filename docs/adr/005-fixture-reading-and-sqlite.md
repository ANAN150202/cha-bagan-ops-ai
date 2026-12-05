# 005 Fixture reading (Part I vs corrected) and SQLite storage

Owner: Jamil. Status: accepted, 5 Dec 2026.

## Context

Two choices had to be made early.

1. **Which reading of the fixtures.** Part I's scenarios A–H came with fixtures written to the
   Part I text. Section 17 later corrected several points against Envoy and Istio behaviour
   (for example the canary numbers in B, which overflow counter carries the 503s, and how
   much retries amplify load in D) and supplied corrected fixtures.
   Part I checks accept either reading if the team says which one it used; Part II checks use
   the corrected one.
2. **Where to store state.** History, incidents and idempotency keys must survive refresh and
   restart, the setup must work on a laptop with no services to install, and a teammate must be
   able to start it from the README.

## Decision

- **The corrected reading is the default.** `fixtures/corrected/` is used everywhere unless a
  request asks for `reading=part1`; the Scenario lab can switch between them to show the
  difference. The headline numbers in the README and `docs/evidence.md` use the corrected
  reading.
- **Thresholds come from configuration.** Objectives, exclusions, the burn ladder, the
  long-window assumption and the safety settings live in `config/platform.toml`. Changing a
  value recomputes from stored data without re-reading telemetry.
- **Long windows are a declared assumption.** The fixtures cover 5 minutes while the ladder's
  windows run up to 3 days. We assume the observed rate is sustained (Part I, Appendix C); the
  "clean-prior" reading of Section 17 can be selected in config (`long_window_assumption`).
- **SQLite for storage.** One file (`data/ops.sqlite3`, or `OPS_DB` in `.env`), using the
  standard library driver, with no server to run. Tests use a throwaway file or `:memory:`.

## Consequences

- The team states one reading, and the judges can see both side by side.
- The baseline is reproducible: anyone can run the same fixtures and get the numbers in
  `docs/evidence.md` (`python scripts/evidence_report.py`).
- C pages under the sustained assumption and would not under clean-prior; the README says so.
- SQLite allows one writer at a time, which fits one API process but not the two load-balanced
  instances R17 asks for. That would need a server database (PostgreSQL) behind the same
  AuditStore port. **Not built.**
