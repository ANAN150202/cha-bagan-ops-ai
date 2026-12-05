# Rules of evidence

Owner: Jamil. Section 14D.

Every result below carries one label:

- **implemented**: the code exists and an automated test exercises it.
- **simulated**: it runs on replayed recordings or a stand-in, not on a live cluster.
- **measured**: the numbers come from a run whose raw output is kept in this repository.
- **proposed**: not built. Listed so nobody mistakes it for done.

A diagram or a screenshot is not evidence here. Each measured row points to its raw output.

## Environment

| | |
|---|---|
| Measured at | 2026-12-05 07:33–07:37 (+06:00) |
| Code | commit `6e2dc95` plus the working-tree changes that added this page (the dashboard exclusion table, the rephrasing tests and `scripts/evidence_report.py`) |
| Machine | Windows 11 Pro (10.0.26300), one laptop, everything local |
| Runtime | Python 3.13.7, Node 24.14.1 |
| Dependencies | `requirements.txt` (fastapi 0.165.1, uvicorn 0.55.0, pinned); `ui/package.json` (react 19.3.1, vite 8.4.1, pinned). The core uses only the standard library. |
| Workload | The organisers' recordings A–H (corrected reading) and I–R, samples X1–X3, three team-made files T1–T3 (`data/test-incidents/`, kept local), incidents generated with seeds 3, 11 and 29 |
| Agent | Rules agent (deterministic, no API key). The language-model agent was not part of this run; see Limitations. |
| Raw results | [`docs/evidence/results-2026-12-05.json`](evidence/results-2026-12-05.json), written by `python scripts/evidence_report.py --out docs/evidence/results-2026-12-05.json` |

To reproduce: run the command above from the repository root. It uses a throwaway database and
uploads folder, so the operator console's data is not touched. It takes about 25 seconds.

## Results

### 1. Exclusion rules and the indicator (R1). Measured, simulated

**Steps:** compute the user-visible indicator at the edge for A–H from the request rows, apply
the three rules from `config/platform.toml [exclusions]`, and compute it again from the metric
series as a second, independent path.

**Expected:** each rule removes only its own rows; both paths agree.

**Observed:**

| Recording | Rows at the edge | Canary removed | Rate-limited removed | Retries removed | Counted | User error rate | Before the rules | Tiers firing | Paths agree |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| A | 30,000 | 0 | 0 | 0 | 30,000 | 14.20% | 14.20% | 1 2 3 4 | yes |
| B | 30,000 | 4,242 | 0 | 0 | 25,758 | 0.07% | 14.20% | none | yes |
| C | 30,000 | 0 | 9,000 | 0 | 21,000 | 0.50% | 30.35% | 3 4 | yes |
| D | 32,400 | 0 | 0 | 2,400 | 30,000 | 4.00% | 11.11% | 1 2 3 4 | yes |
| E | 30,000 | 0 | 0 | 0 | 30,000 | 0.04% | 0.04% | none | yes |
| F | 30,000 | 0 | 0 | 0 | 30,000 | 14.20% | 14.20% | 1 2 3 4 | yes |
| G | 30,000 | 0 | 0 | 0 | 30,000 | 14.20% | 14.20% | 1 2 3 4 | yes |
| H | 30,000 | 0 | 0 | 0 | 30,000 | 65.68% | 65.68% | 1 2 3 4 | yes |

**Where to see it:** the dashboard's "Indicator and exclusions per replayed recording" table
(implemented, `GET /operator/exclusions`) lists the same counts for every recording replayed in
the console, with a total per rule. Test: `tests/test_custom.py`
`test_exclusion_counts_per_replayed_recording`.

**Limitations:** the indicator is measured at the edge service (gateway-edge), and every
request row in these recordings goes to payments-api through it, so the per-service table has
one service per recording. I–Q carry counters
and no request rows, so the rules do not apply to them and the dashboard says so. C pages
because long windows assume the observed rate is sustained (see README, Assumptions).

### 2. New incidents: detection, investigation and grading. Measured, simulated

**Steps:** upload T1–T3 and register three generated incidents (seeds 3, 11, 29). Replay each
at full speed with the rules agent, then grade the answer against the file's answer key. The
agent never sees the key.

**Expected:** the detector opens the incident on its own, and the agent names the object and
field in the answer key.

**Observed:**

| Incident | Detector trigger | Engine | Agent | Agent steps | Replay to graded answer |
|---|---|---|---|---:|---:|
| T1 (pool overflow, ledger) | burn 75.8× crossed the page line | pass | pass | 8 | 2.65 s |
| T2 (deadline exceeded, fx) | burn 77.5× crossed the page line | pass | pass | 8 | 2.64 s |
| T3 (host ejection, kyc) | burn 110.8× crossed the page line | pass | pass | 8 | 2.63 s |
| Generated, seed 3 | burn 10.0× crossed the page line | pass | pass | 8 | 2.63 s |
| Generated, seed 11 | burn 15.0× crossed the page line | pass | pass | 8 | 2.63 s |
| Generated, seed 29 | burn 115.8× crossed the page line | pass | pass | 8 | 2.64 s |

**How the time was measured:** wall-clock time inside one process, one incident at a time
(concurrency 1), a single run per incident, replay speed set to zero seconds per minute. It
covers replay, detection, the agent run and grading. It is not a latency claim for a live
system.

**Limitations:** this is the rules agent. The language-model agent's results depend on the
free model tier's rate limit (about 8,000 tokens a minute) and were not measured in this run.

### 3. Rephrasing a fault changes the analysis. Measured

**Steps:** build the same incident three times with the same seed and the same title
("Payments calls to fx-rates-service timing out"), changing only the fault inside the
telemetry. Then keep the telemetry and change only the title to something misleading.

**Expected:** the cause follows the telemetry, not the identifier or the title.

**Observed:**

| Fault in the telemetry | Cause named | Matches the key |
|---|---|---|
| deadline exceeded | VirtualService/payments-to-fx `http[0].retries.perTryTimeout` | yes |
| pool overflow | DestinationRule/fx-rates-service `trafficPolicy.connectionPool.tcp.maxConnections` | yes |
| host ejection | DestinationRule/fx-rates-service `trafficPolicy.outlierDetection.maxEjectionPercent` | yes |

With the title "Ledger connection pool overflowing" on unchanged timeout telemetry, the cause
stays the timeout field. Tests: `tests/test_custom.py`, class `Rephrasing`, including the
rules agent following the changed fault.

### 4. Calibration. Measured

**Steps:** `GET /operator/calibration?run_rules=true`. This runs the rules agent and scores every
finished run that has ground truth: A (Part I acceptance cases), P (Section 21), X1–X3, T1–T3,
the generated incidents and the rephrased ones.

**Observed:** attribution precision 1.00 over 18 runs; correct abstention 1.00 over 2 runs
(P and X3, where no change explains the failure); evidence-path validity 1.00 over 167 cited
evidence ids, so every id the agent cited exists.

**Limitations:** some incidents were run twice (once in result 2, once here), so the 18 runs
cover 12 distinct incidents. Ground truth for I–O and Q is held by the organisers, so those are
not scored.

### 5. Human checkpoints (R15, R16). Implemented, measured

- **Approval timeout:** a plan nobody approves within 15 minutes is escalated, never approved
  automatically; a person can take ownership and return it to planning. Tests:
  `tests/test_checkpoints.py`. Manual browser check, 5 Dec 2026: the escalation fired live at
  01:24:14 and "Take ownership" returned the incident to planning.
- **Hourly action budget:** at most 20 executed actions an hour (`config/platform.toml`); a
  breach is refused with the guard named in the audit log. Test: `test_fix_refused_when_the_hour_is_used_up`.
- **Take over:** a person stops a running agent; a model reply that arrives afterwards is
  discarded. Test: `test_a_person_stops_a_running_agent`. Browser check: the agent stopped at
  step 6.

### 6. Persistence across a restart. Implemented, measured

**Steps:** `tests/test_restart.py` starts the API in one process, replays X1, X3 and I and
approves I, then starts a second process on the same database.

**Observed:** the inbox, the error budget, the grade, the three watches, the agent runs and the
pending question on X3 all come back; the next incident id does not repeat an old one.

### 7. Guardrails on a faulty model (scenario R). Implemented

Broken model replies are replayed; each one is rejected by a named guardrail layer, and the
budget guardrail stops the run. Test: `tests/test_agent.py`
`test_r_faulty_model_rejected_and_budget_stops_it`. Injection-like text in an upload is flagged,
not followed: `test_instruction_like_text_is_flagged_not_refused`, `test_q_injection_flagged_and_real_cause_found`.

### 8. Reset keeps the audit log. Implemented

"Reset demo data" archives the database file to `data/archive/` and starts a new one; nothing is
deleted, and the autonomy level and kill switch carry over. Test: `tests/test_custom.py` class `Reset`.

### 9. Automated tests. Measured

`python -m unittest discover -s tests -t .` ran 139 tests in 108.6 s, all passing
(2026-12-05 07:33 +06:00). `tests/test_architecture.py` checks that `core/` imports only the
standard library and itself. Tests that exercise a state transition and assert on the resulting
history include `tests/test_r5_r6.py` and `tests/test_checkpoints.py`.

## What is simulated

- **Telemetry** is replayed from the organisers' recordings, never live. The quiet dashboard is a
  healthy stretch of recording I mapped onto the wall clock and labelled "Replayed telemetry".
- **The mesh and the cluster.** After-fix numbers on A–H come from replaying the window with the
  attributed mechanism removed. For I–Q an approved action is recorded, not applied.
- **Verification (R12).** After a fix, the simulated cluster gives one after-fix reading. The
  10-minute hold is configured but not observed, and the `symptom_resolved` event says so
  (`hold_observed: false`, `samples: 1`). Sustained recovery is not proven.
- **Git and Argo CD.** Reverts and rollbacks are recorded as audit events; no pull request is opened.

## Proposed (not built)

R7 (a real OpenTelemetry Collector), R8 (72-hour SLO evaluator with timeslices), R9 (query
languages), R10 in full (change ranking), R11 (Git pull-request saga), R13 (the platform's own
telemetry and the three 14B alerts), R17 (two API instances behind a load balancer), live
telemetry adapters, the outbox pattern, the chaos test, and a lint or format check in the build.
