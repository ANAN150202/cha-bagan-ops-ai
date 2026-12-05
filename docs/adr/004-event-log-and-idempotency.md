# 004 Append-only event log and idempotency keys

Owner: Jamil. Status: accepted, 5 Dec 2026.

## Context

An incident commander is judged afterwards on what it did and why. Every human decision, agent
step, guardrail refusal and action must be recorded, must survive refresh and restart, and must
still be readable while the monitored service is down. An action must never run twice because
a button was clicked twice, a request was retried or the API restarted mid-action.

## Decision

- **History is an append-only event log** in SQLite (`adapters/store/sqlite_store.py`, table
  `events`). Events are only inserted; the store has no update or delete for them. Each event
  has an id, entity, type, actor, timestamp, note and data.
- **State is rebuilt from events.** The autonomy level and kill switch are replayed from the
  platform's events; an agent run is rebuilt from its `agent_step` and `agent_stopped` events
  after a restart (`restore_run` in `app/api/agent.py`). The current incident record is kept in
  its own table as a projection for fast reads, and the operator console's working state is
  saved alongside (`console_docs`), so a restart brings back the inbox, the budget, the watches
  and pending questions.
- **Every action has an idempotency key** built from the action and its target (for example
  `roll_back:<object>:<field>:<previous value>`). Before executing, the lifecycle service looks
  the key up (table `idempotency`); if it was already applied, the earlier outcome is returned
  and recorded as a replay instead of running again.
- **Reset archives; it never deletes.** "Reset demo data" moves the whole database file to
  `data/archive/` and starts a new one, carrying over the autonomy level and kill switch.
- **The store never reads telemetry**, so history stays available when telemetry does not.

## Consequences

- Restart persistence is tested with two separate processes on one database
  (`tests/test_restart.py`). A repeated submission returns the earlier result
  (`tests/test_r5_r6.py`).
- The post-incident review and the History & audit page are generated from the same events, so
  they cannot drift from what happened.
- SQLite is one file with one writer, which suits a single API process (ADR 005).
- **Not built yet:** the transactional outbox (state change and outgoing message in one
  transaction, dispatched by a worker; `app/worker/main.py` is a placeholder), full CQRS
  projections for every dashboard, and the chaos test that kills a worker mid-action.
