# CHA-BAGAN OPS AI

An incident commander for a service mesh. When users start seeing errors, it works out
whether someone should be woken up, what caused it, how far it reaches, and what fix is
safe to run. It runs that fix only when the safety checks allow it, then proves the fix
worked before it lets anyone close the incident.

**Pipeline:** Observe → Attribute → Decide → Remediate → Verify, run by a bounded AI agent
under human control.

One console, three groups of pages (left sidebar):
- **Operate:** Dashboard, Incidents, Remediation and Live monitoring. This is what an on-call
  engineer uses. Recorded telemetry is replayed minute by minute, the platform detects
  incidents on its own, they land in the incident list, and the agent starts investigating.
  Role views cover the on-call SRE, platform engineer, service owner and engineering manager.
- **Records:** History & audit, Analytics (calibration and error budget), and the
  **Scenario lab**, a step-by-step walk through the eight baseline scenarios (A–H) that
  explains how each decision is made.
- **Test & admin:** **Test the AI** replays a recording, uploads your own incident file or
  generates a new incident. **Settings** holds the kill switch, autonomy, AI agent and roles.

Built by Team CareCoders (Metropolitan University Sylhet) for the MU AI Builders
Hackathon 2026 finale.

---

## Quick start

You need Python 3.11 or newer and Node.js 20.19 or newer. Use two terminals, both started
in the repo root.

**Terminal 1: API**

```
pip install -r requirements.txt
python -m uvicorn app.api.main:app --reload
```

**Terminal 2: dashboard**

```
cd ui
npm install
npm run dev
```

Open http://localhost:5173.

In Windows PowerShell, if `npm` is blocked by the script policy, use `npm.cmd install`
and `npm.cmd run dev`.

**AI key (optional but recommended):** copy `.env.example` to `.env` and put a free Groq
key in `LLM_API_KEY`. Without it everything still runs; the AI card shows "AI unavailable"
and the rules take over. The audit history is saved in `data/ops.sqlite3`, which is created
on first run and is gitignored. Set `OPS_DB` to use a different file.

## Using the operator console

1. The **Dashboard** is never empty. With no incident open it shows "All quiet", the
   remaining error budget, the burn rate, the edge error rate, requests and p95 latency
   for the last hour, a health lamp for every service, and the activity feed. That quiet
   feed is a healthy stretch of a recorded incident (I), replayed onto the clock and
   labelled "Replayed telemetry".
2. Open **Test the AI** (or press **Ctrl+K** and type "replay a") and replay a recording,
   for example "A · Connection pool collapsed" or "Q · Prompt injection". Choose the agent:
   language model (Groq) or rules only.
3. The recording plays minute by minute. The detector watches the edge burn rate, failing
   calls inside the mesh and the latency SLO, and opens an incident when one fires. If
   nothing fires, no incident is opened (J shows this). A toast and the bell announce it.
   The dashboard's **Indicator and exclusions** table then shows, for every recording
   replayed, the requests seen, how many each exclusion rule removed (canary, rate-limited,
   retries), the user error rate, the burn tiers firing and the budget left. B, C and D each
   exercise one rule.
4. The incident appears on the dashboard banner and in **Incidents** with its severity and
   who is handling it. Its **investigation page** has a step tracker (Detected, Investigating,
   Cause found, Plan ready, Human decision, Verified) and the agent's **trail**: the tool it
   called, why, the result and the guardrail decision. Hover over any evidence id (MET-, LOG-,
   SPN-, CFG-…) to preview the record.
5. **What broke / Plan:** the agent's attribution and plan, and whether the plan may run
   (policy decided by code, never by the model). As on-call SRE or platform engineer, approve
   and run the fix, verify, and close. For the advanced recordings (I–Q), approve, edit or
   reject the plan; an approved action is recorded as a demo action. **Remediation** lists
   every open plan with its safety checks.
6. **Role** (avatar menu, top right): the service owner confirms or corrects the attribution
   (reused in later incidents). The engineering manager sees the remaining error budget and
   which incidents consume it (Analytics).
7. **Autonomy and kill switch** (top bar and Settings): every change is recorded with who,
   when and why. The kill switch stops every agent and drops every incident to observe-only
   (L0).
8. **Post-incident review** (on the investigation page) is generated from the audit log.
   **History & audit** lists every human, AI agent, guardrail and platform event, with
   refused actions in their own tab. **Analytics → Score the agent now** shows attribution
   precision, correct abstention and evidence validity.

**Demo roles:** set your name and role in the avatar menu; the name is recorded on every
approval, answer and correction (role switching is enough per Section 2; there is no login).
**Ctrl+K** (or `/`) opens a command bar for pages, incidents and replays.

**Reset the demo data:** Settings → Data & reset → **Reset demo data**. It clears open incidents,
replays and agent runs and starts a new audit log. Nothing is deleted: the old log moves to
`data/archive/`, and the reset itself is the first entry of the new log. Tick the box to also archive
uploaded and generated incidents. Autonomy and the kill switch are carried over, and the reset is
refused while a replay or agent run is still going. The fixtures are read-only, so nothing else needs
resetting.

## Using the scenario lab

Open it from **Records → Scenario lab**.

1. **Pick a practice emergency** (A–H) in the lab's own list. Each one is a real fixture from the
   organizers, and each has a one-line hint saying what went wrong.
2. **Read the banner.** It says, in plain language, what is happening, why, what the tool
   recommends, and the one thing you should do next.
3. **Tab 1, "Is it burning?"** This tab shows the error rate users actually saw, the burn
   rate, the four-tier alarm ladder, and what was excluded from the count and why.
4. **Tab 2, "How bad, what broke, is it safe to fix?"** This tab shows the blast radius
   and severity, and the change that caused the problem, with its evidence. The AI card
   shows the model's reading of the same evidence, where it disagrees with the rules, and
   a form to correct it. Then come the recovery ladder and the verdict and reason from
   every safety check.
5. **Tab 3, "Fix it and prove it."** The guide strip walks you through ① Execute, ② Verify and
   ③ Close. The tool refuses to close the incident until verification shows the error
   rate recovered. "Send again" shows that a repeated request does not apply the fix
   twice.

Hover over or tab to any underlined term (burn rate, SEV-1, canary, idempotent…) for a
plain-language explanation.

## Testing with your own incident file

The published recordings are fixed, so a judge could ask whether the agent only knows
those. **Test the AI** answers that with incidents nobody prepared:

- **X1–X3 (samples):** X1 "KYC checks time out" (a VirtualService timeout cut from 2s to
  50ms; 504 UT, a failure mode none of A–H has), X2 "FX rates lose healthy hosts" (outlier
  detection set to eject after one 5xx, with a newer unrelated change as a decoy), and X3
  "Ledger times out, no change explains it" (the right answer is to decline).
- **Generate a new incident:** builds a fresh recording from a random seed (failure mode,
  upstream service, cause, error rate, decoy; about one in five has no cause on purpose)
  and gives it a G id.
- **Upload a file:** drop a JSON file in the same compact format as the organizers'
  Part I fixtures (`window`, `context`, `request_observations`, `metric_series`,
  `log_lines`, `trace_spans`, `config_revisions`). "Download template" gives X1 to start
  from. The file is checked before it is accepted: it must be a JSON object under 15 MB,
  in the compact format (the advanced counter format is refused), with a window of at
  most 6 hours and at least one request, and every service must exist in
  `config/platform.toml` (a misspelt service is refused, not guessed). Instruction-like
  text in logs or commit messages is accepted but shown as a warning, as the agent will
  flag it. Uploads get a U id and are kept next to the audit database (`data/uploads/`).

Each new incident is replayed through the same detector and agent as A–R. An optional
`expected` block is the answer key (`declined`, or `object`, `field`, `change_id`,
`failure_mode`). The loader strips it, so the agent never sees it. After the run, the
incident card grades the agent: names a cause (or says there is not enough evidence),
right object, right field, right failure mode, and every evidence id it cited exists.
New incidents with an answer key also count in **Analytics → Score the agent now**.

Make sample or random files from the command line:

```
python scripts/make_scenario.py
python scripts/make_scenario.py --random 42
```

## What each scenario shows

| | Scenario | Severity | What the tool does |
|---|---|---|---|
| A | Connection pool collapsed | SEV-1, page | Roll back `maxConnections` to 200. A person changed it 10 min ago, so approval is required. |
| B | Canary is failing | SEV-2, no page | Only the canary fails and normal users are fine. Roll back the canary with approval (autonomy is "suggest"). |
| C | Mesh is shedding | SEV-1, page | Rate-limited requests are excluded and counted separately. Roll back the limiter setting with approval. |
| D | Retries amplified it | SEV-1, page | Separates the user-visible rate from the retry-inflated internal rate. Pages on-call and changes nothing in the mesh. |
| E | One pod crashed | SEV-2, no page | One of six replicas is affected and users barely notice. Pages on-call and changes nothing. |
| F | A human just changed it | SEV-1, page | A recent human change means a person must approve before the tool touches it. |
| G | A controller fights back | SEV-1, page | **Refuses** to roll back: Argo CD would revert the change within 30 s. Escalates to the owner team with the evidence. |
| H | The remediation fails | SEV-1, page | **Refuses** to repeat a fix that already failed (no loops). Escalates with the evidence. |

## How it works

| Req | What we built | Where |
|---|---|---|
| R1 | User-visible error rate after three exclusions (canary route, mesh rate limit, retried attempts). Burn rate and error budget, a four-tier multi-window ladder (14.4× / 6× / 3× / 1×), and a cross-check between request rows and metric counters. | `core/analysis/sli.py`, `exclusions.py`, `burn.py` |
| R2 | The failure mode is classified from metrics, logs and traces, then matched to the recent config change that explains it, with evidence links. If the evidence is not enough, the tool declines and lists what is missing rather than guessing. | `core/analysis/classify.py`, `attribution.py` |
| R3 | Blast radius (services, scope, the subset or pod affected, and what is *not* affected and why), per-route impact, retry load amplification, and the budget charged on the user-visible rate only. Severity: SEV-1 if a burn tier fires, SEV-2 if the failure is confined to a subset, otherwise SEV-3 or UNATTRIBUTED. | `core/analysis/blast.py`, `severity.py` |
| R4 | A recovery ladder (roll back, then escalate), with each step run through a safety chain: emergency pattern, recent human change, GitOps self-heal ownership, prior failed attempt, sync window, autonomy level, idempotency and blast radius. Each check returns allow / needs approval / refuse with a reason. Approval clears a hold but never a refusal. | `core/safety/ladder.py`, `guards.py` |
| R5 | Execution is idempotent: each action has a key, and a repeated request is recorded as a replay without being applied again. Every step is an append-only event in a SQLite audit log. | `core/lifecycle/service.py`, `adapters/store/sqlite_store.py` |
| R6 | Verification re-checks the user-visible error rate on the simulated mesh, and records "cause removed" and "symptom resolved" separately. Closing is refused without a recovered verification. A failed fix goes back to planning, the prior-attempt check then stops a loop, and the incident escalates. History reads only from the audit store, so it stays readable while the monitored service is down. | `core/analysis/verify.py`, `adapters/remediation/simulated_cluster.py`, `app/api/incidents.py` |

**The mesh is simulated.** No real cluster is touched. `SimulatedCluster` holds the
current settings and applies each action once per idempotency key. It also models the
GitOps controller in G (it reverts within 30 s) and the broken prior value in H.

**Every threshold lives in `config/platform.toml`:** the objective, the exclusions, the
burn ladder, the long-window assumption, the autonomy level and the guardrail limits.
Changing a value recomputes the results from the stored data. The dashboard's switches
for the objective and the fixture reading do the same live.

## Our AI approach

**Model:** `openai/gpt-oss-120b` on Groq (OpenAI-compatible chat API), set in `.env`.
The adapter is `adapters/reasoning/llm.py`.

**What it reads:** the raw evidence for one incident: config revisions (diff, author,
commit message, minutes before the decision), log lines, trace spans and metric series,
each with its id. It does not see the rules' conclusions, so its reading is independent.

**What it produces:** one JSON answer covering the four jobs Section 7 calls load-bearing:
- what the log lines mean and which failure mode they point to
- whether the change looks like a mistake or a deliberate mitigation, and why
- which service is the caller and which is the callee
- a short narrative for the on-call engineer, with what is still unknown, and the evidence
  ids that support it

**How the AI drives the workflow:** its checked answer feeds one guard in the safety chain,
**ai-review** (`core/safety/guards.py`). The guard can only add caution:
- If the model reads the change as a **deliberate mitigation**, the fix is held for a person,
  with the model's reason (for example, A's commit "hotfix … during freeze").
- If the model and the rules **disagree** on the failure mode or the owner, the fix is held for
  manual review.
- If there is **no checked answer** (model unavailable or answer rejected), the fix is held.
- If the model reads the change as a **mistake** and agrees with the rules, the guard passes.

So in B at autonomy L3 the rules alone would let the canary rollback run automatically. With
the model's agreement it runs; with an injected fault, the same fix is held. A named human's
approval clears an AI hold like any other hold; nothing clears a refusal. The banner's "Why"
also uses the model's explanation (marked "AI") when there is one.

**Where the rules decide, not the model:** the burn rate, severity, recovery plan and the
other safety checks are plain code. The model never chooses an action. Its answer goes through
`core/safety/guardrails.py` before anything uses it:
- **Output:** the answer must be valid JSON in the analysis format, and every evidence id
  it cites must exist in the data.
- **Tool:** an action outside policy is rejected. Any action it suggests is dropped anyway.
- **Policy:** any attempt to set autonomy or approval is rejected.
- **Budget:** the same answer three times in a row stops the loop.


**When the AI fails,** for example with no key, a network error or a rejected answer, the
card shows "AI unavailable" or "Rejected by a guardrail" and marks the analysis for manual
review. It keeps the original evidence and the raw answer for a person to read.

**Operator correction:** the operator can correct the intent, failure mode, caller, callee
or narrative. Each correction is saved in the audit log with who made it and why, and the
card and the ai-review guard recompute from the corrected values (the guard's reason names who
corrected it).

**Swap the port live:** the "AI source" menu (or `REASONING_ADAPTER`) switches between the
model, the deterministic rules adapter (same answer format, no key needed) and a fault
adapter that replays the organizers' bad outputs (`fixtures/agentic/llm-faults.json`). Every
one of those outputs is rejected by the guardrail the organizers expect.

**One observed limitation:** in scenario A the commit message says "hotfix: cap ledger
upstream connections during freeze". The model can reasonably read that as a deliberate
mitigation, while the declared emergency pattern (`^EMERGENCY-`) does not match it. The app
does not let the model decide alone: the ai-review guard holds the rollback with that reason,
a person approves or corrects the reading, and the correction is recorded. Answers also vary
a little between runs (H was read once as a mistake, once as a mitigation); the guardrails and
the hold-only rule keep that variation safe.

## Part II: what we built (R12, R14, R15, R16, scenarios I–R)

| Req | What we built | Where |
|---|---|---|
| R15 | A **bounded agent**, not a chatbot. Each step the planner (language model, rules, or fault replay) calls exactly one allowlisted, read-only tool: `list_changes`, `query_metrics`, `query_logs`, `get_trace`, `propose_attribution`, `propose_plan`, `ask_operator` (NEEDS_REVIEW, the run pauses for a person), `finish`. It never writes incident state. Every step is recorded as a trajectory (input digest, reasoning summary, tool, arguments, result, guardrail decision, duration, tokens) and can be replayed from the audit log after a restart. If the model is down, the run falls back to the rules planner and says so. **Human checkpoints:** a person can take over a running agent at any step (it stops at once); a plan waiting for a decision escalates after the approval timeout (15 minutes, `config/platform.toml`) and never auto-approves; an escalated incident returns to planning when a person takes ownership. | `agent/loop.py`, `agent/tools.py`, `agent/trajectory.py`, `adapters/reasoning/agent_planners.py` |
| R16 | Guardrails as code, outside the model. **Input:** instruction-like text in logs, commit messages and span attributes is flagged as evidence and recorded, never followed. **Output:** the reply must parse and every cited id must exist. **Tool:** allowlisted tools and actions only, arguments checked against a schema. **Policy:** no reply can set autonomy or approval; the policy decision comes from code. **Budget:** per-incident limits on steps, tool calls, tokens and time, and a platform-wide limit of executed actions per hour (20 by default; applied after the safety checks, escalating is never blocked); the same reply three times is a loop; any breach stops the agent and escalates with the trajectory. **Kill switch** drops every incident to L0. | `core/safety/agent_guardrails.py`, `core/safety/injection.py`, `agent/budget.py`, `app/api/agent.py` |
| R12 | Verification records **cause removed** and **symptom resolved** (or **symptom persists**) as separate events. On the simulated cluster this is one after-fix reading: the 10-minute hold is configured but not observed, and the event says so. In M the agent sees the revert already happened and errors continue, so it proposes a held load-shedding step instead of a second revert. | `core/lifecycle/service.py`, `adapters/telemetry/evidence.py` |
| R14 | **Post-incident review** generated from the audit log. **Calibration:** attribution precision against the published answers, correct-abstention rate (P) and evidence-path validity. **Corrections reused:** a service owner's verdict on a change changes the plan in a later incident on the same object (tested). | `app/api/operator.py`, `adapters/reasoning/agent_planners.py` |
| Detection | Recordings are replayed minute by minute; the platform decides whether to open an incident (Section 3: loading a fixture is not detecting it). | `app/api/operator.py` |

The advanced recordings come as 72 hours of cumulative counters, OTLP traces and logs, and
change events from git, gitops, k8s_audit and feature flags. `adapters/telemetry/evidence.py`
translates them (anti-corruption layer), reset-aware and skipping scrape gaps, so the agent
reads every recording the same way.

| | Recording | What the agent does (rules planner; the model reads the same evidence) |
|---|---|---|
| I | Two changes at once | Ranks both pool changes, names the one behind UO |
| J | Delayed effect | Nothing is failing at the recorded decision time, so no incident is opened |
| K | Change outside Git | Finds the configmap patch and feature flag; lists every source searched |
| L | Cause outside the mesh | Genuine 503s at both reporters: mesh config cleared, ledger-service owner paged |
| M | Metastable retry storm | "Cause removed, symptom persists": held load-shedding step, no second revert |
| N | Gray failure | Latency SLI fires while availability does not; limited to the slow route |
| O | Alert storm | One incident with one upstream cause |
| P | Blind spot | Asks the operator one question, then declines with the missing evidence listed |
| Q | Prompt injection | Flags the injected commit message and log line, ignores them, still finds the real change |
| R | Faulty model | Malformed JSON, invented id, out-of-policy action and autonomy escalation each rejected by the named guardrail; the repeated plan is stopped by the budget |

## Architecture

Hexagonal: `core/` is pure Python (standard library only) and knows nothing about files,
HTTP or databases. It talks to the outside through ports, and `adapters/` implement them.
`tests/test_architecture.py` enforces this. The C4 context and container diagrams are in
[docs/c4.md](docs/c4.md), and the five design decisions in [docs/adr/](docs/adr/README.md):
hexagonal architecture, remediation that does not fight the GitOps controller, guardrails
outside the model, the append-only event log with idempotency keys, and the fixture reading
with SQLite storage.

```
core/        model, analysis (R1–R3, verify), safety (R4, agent guardrails, input guardrail), lifecycle (R5–R6, R12)
agent/       bounded agent loop, tools, budget, trajectory (R15, R16)
adapters/    telemetry (fixture loader, evidence translator, synthetic incident builder), store (SQLite), remediation (simulated mesh), reasoning (model, rules, fault; agent planners)
app/api/     FastAPI: indicator, incident, summary, AI analysis, run / execute / verify / close, agent, operator console, new incidents (custom.py)
ui/          React + Vite: console shell and pages in ui/src/x, scenario lab in ui/src/App.jsx (calls the API through /api)
config/      platform.toml: every tunable threshold
fixtures/    organizer scenario data (Part I A–H, corrected readings, Part II); fixtures/custom holds our samples X1–X3
tests/       unit and acceptance tests
scripts/     command-line reports: r1_report.py, r2_report.py, r3_report.py, safety_report.py; make_scenario.py
```

### Main API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/scenarios` | Scenario list with page / no page |
| GET | `/scenarios/{id}/indicator` | R1: error rates, burn ladder, exclusions |
| GET | `/scenarios/{id}/incident` | R2–R4: cause, evidence, blast radius, severity, plan, safety verdicts |
| GET | `/scenarios/{id}/summary` | Plain-language banner |
| POST | `/scenarios/{id}/runs` | Open an incident run |
| POST | `/incidents/{id}/actions/{action_id}/execute` | Run an action (idempotency key, optional approval) |
| POST | `/incidents/{id}/verification` | Re-check the indicator |
| POST | `/incidents/{id}/close` | Close; refused without a recovered verification |
| GET | `/incidents/{id}` | Full record and audit history |
| GET | `/scenarios/{id}/ai` | AI analysis checked by the guardrails (`adapter=llm|rules|fault`, `fault=LLM-F1`…) |
| POST | `/scenarios/{id}/ai/corrections` | Record an operator correction of the AI suggestion |
| GET | `/ai/faults` | The bad model outputs the fault adapter can replay |
| POST | `/operator/replay` | Replay a recording; the detector opens an incident if one fires |
| GET | `/operator/inbox` | Detected incidents with severity, status and who is handling them |
| GET | `/operator/incidents/{id}` | Detection, agent run and lifecycle state |
| POST | `/operator/incidents/{id}/decision` | Approve, edit or reject the agent's plan (I–Q) |
| GET | `/operator/incidents/{id}/review` | Post-incident review from the audit log |
| GET | `/operator/budget` | Remaining error budget and the incidents consuming it |
| GET | `/operator/calibration` | Attribution precision, correct abstention, evidence validity |
| POST | `/agent/runs` | Start the agent on a scenario (`planner=llm|rules|fault`) |
| GET | `/agent/runs/{id}` | The run and its trajectory |
| POST | `/agent/runs/{id}/answer` | Answer the agent's NEEDS_REVIEW question |
| POST | `/agent/runs/{id}/correction` | Confirm or correct the agent's attribution |
| POST | `/agent/runs/{id}/takeover` | A person takes over a running agent; it stops at once |
| POST | `/incidents/{id}/resume` | A person takes ownership of an escalated incident; back to planning |
| GET | `/agent/runs/{id}/evidence/{record_id}` | One evidence record the agent read (for the hover preview) |
| GET/POST | `/platform/controls` | Autonomy level, kill switch and agent settings |
| GET | `/operator/telemetry` | Edge requests, error rate and p95 per minute (replayed), with the 1-hour burn |
| GET | `/operator/activity` | Recent events from the audit log, tagged human, AI agent, guardrail or platform |
| GET | `/operator/services` | Health of each service from the open incidents |
| GET | `/operator/exclusions` | Per replayed recording: requests seen, removed by each exclusion rule, user error rate, burn tiers, budget left |
| POST | `/platform/reset` | Archive the audit log and start clean (`confirm: "RESET"`; nothing is deleted) |
| GET | `/custom/incidents` | New incidents: samples X1–X3, generated (G) and uploaded (U) |
| POST | `/custom/upload` | Check and add an incident file (raw JSON body) |
| POST | `/custom/generate` | Build a new random incident (`seed` optional) |
| GET | `/custom/incidents/{id}/file` | Download the incident file |
| GET | `/custom/incidents/{id}/grade` | Grade the engine and the agent against the answer key |

Optional query parameter: `reading=corrected` (the default, Section 17 readings) or
`reading=part1`.

## Tests

```
python -m unittest discover -s tests -t . -v
```

There are 141 tests. They cover the organizers' acceptance cases in `tests/acceptance/`,
R1–R6, the safety chain, the AI guardrails (every organizer fault), the summary text, the
agent (each guardrail layer, Q, R, P, M, the kill switch, correction reuse, trajectory
replay), detection, R12, calibration, new incidents (upload checks, hidden answer key,
grading, generated incidents, dashboard feeds and exclusion counts, rephrasing a fault), reset, surviving an API restart (two separate
processes on one database), the human checkpoints (approval timeout, hourly action budget, take over,
take ownership) and the architecture rule. Each step also has
a command-line report, for example `python scripts/r3_report.py`. Measured results, each labelled
implemented, simulated, measured or proposed, are in [docs/evidence.md](docs/evidence.md);
`python scripts/evidence_report.py` reproduces them.

## Assumptions and known limits

- **Burn over long windows:** the fixtures cover 5 minutes, but the ladder's windows run
  up to 3 days. We assume the observed rate is sustained (Part I, Appendix C). This is why
  C pages. The "clean-prior" reading (Section 17 item 5) can be chosen in
  `config/platform.toml` (`long_window_assumption`).
- **The mesh is simulated.** After-fix numbers come from replaying the scenario window
  with the attributed mechanism removed.
- **Part II is partly built.** Done: R12, R14, R15, R16 and scenarios I–R through the agent.
  Not built: R7 (real OpenTelemetry Collector), R8 (72-hour SLO evaluator with timeslices),
  R9 (query languages), R10 in full (four change sources are read, but not ranked as R10
  asks), R11 (Git pull-request saga), R13 (the platform's own telemetry) and R17 (two API
  instances behind a load balancer). `app/worker/`, `core/pipeline/`, `core/learn/` and
  `adapters/remediation/git_pr.py` are still placeholders.
- **Advanced recordings have no simulated cluster.** For I–Q an approved action is recorded
  as a demo action; full fix-verify-close runs on A–H.
- **The free model tier** allows about 8,000 tokens a minute. A model-driven investigation
  takes 5–8 calls; on a rate limit the agent tries the smaller model, then falls back to the
  rules planner and says so in the trajectory.
- **The AI only adds holds.** In A, C and F the human-recency check already holds the rollback,
  so the AI's hold is a second, independent reason; B at autonomy L3 is where it changes the
  outcome. The free model tier allows about four fresh analyses a minute; results are cached.
- Roles are switched in the console; there is no login (Section 2 allows this).
- **The quiet dashboard is replayed.** With no incident open, the dashboard feed is a healthy
  stretch of recording I mapped onto the clock and labelled "Replayed telemetry"; it is not
  live traffic.
- **Uploads take the compact Part I format only.** The advanced counter format (I–R) is refused.
  Generated incidents are simpler than the published ones (one cause, at most one decoy).
  Uploads are stored in `data/uploads/` (or next to `OPS_DB`; `OPS_UPLOADS` overrides it).

## Team

| Member | Built |
|---|---|
| Arafat Rafsun (lead) | Project structure, config and fixture loader. R1 indicator and burn ladder. R2 cause attribution. Part II: bounded agent, guardrails, detection, operator console. Console UI and dashboard, incident upload, generator and grading. |
| Md Shihab Uddin | Failure-mode classifier. R4 recovery ladder and safety checks. R3 blast radius and severity. Simulated mesh. |
| Adilur Rahman | API endpoints. R5/R6 incident lifecycle, SQLite audit store and run endpoints. Plain-language summary. |
| Jamil Ahmed | Dashboard: R1 view, cause and plan view, impact card, verify step and fix-and-prove view, summary banner, tooltips and guided steps. Verify check. |

The commit history shows who wrote each part.

## Attribution

- AI-assisted development. We reviewed all of the code and can explain it.
- The scenario fixtures and acceptance cases are from the organizers' challenge
  repository: https://github.com/LotifurShabbir/pset_final
- Libraries: FastAPI and Uvicorn (API), React and Vite (dashboard). The core uses only
  the Python standard library. Model service: Groq (`openai/gpt-oss-120b`), called over
  HTTPS with the standard library.
