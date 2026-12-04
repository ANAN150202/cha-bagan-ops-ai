# CHA-BAGAN OPS AI

An incident commander for a service mesh. When users start seeing errors, it works out
whether someone should be woken up, what caused it, how far it reaches, and what fix is
safe to run. It runs that fix only when the safety checks allow it, then proves the fix
worked before it lets anyone close the incident.

**Pipeline:** Observe → Attribute → Decide → Remediate → Verify, run by a bounded AI agent
under human control.

Two ways in:
- **Operator console** (opens by default): what an on-call engineer uses. Recorded telemetry
  is replayed minute by minute, the platform detects incidents on its own, they land in an
  inbox, and the agent starts investigating. Role views for the on-call SRE, platform
  engineer, service owner and engineering manager.
- **Scenario lab:** a step-by-step walk through the eight baseline scenarios (A–H), for
  explaining how each decision is made.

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

1. Open **Demo controls** (bottom left; it is a test tool, not part of the operator's
   screen) and click a recording, for example "A · Connection pool collapsed" or
   "Q · Prompt injection". Choose the agent: language model (Groq) or rules only.
2. The recording plays minute by minute. The detector watches the edge burn rate, failing
   calls inside the mesh and the latency SLO, and opens an incident when one fires. If
   nothing fires, no incident is opened (J shows this).
3. The incident appears in the **inbox** with its severity and who is handling it. The
   agent's **trajectory** shows each step live: the tool it called, why, the result and the
   guardrail decision.
4. **What broke / What to do:** the agent's attribution and plan, and whether the plan may run
   (policy decided by code, never by the model). As on-call SRE or platform engineer, approve
   and run the fix, verify, and close. For the advanced recordings (I–Q), approve, edit or
   reject the plan; an approved action is recorded as a demo action.
5. **Viewing as:** switch role. The service owner confirms or corrects the attribution (reused
   in later incidents). The engineering manager sees the remaining error budget and which
   incidents consume it.
6. **Autonomy and kill switch** (top bar): every change is recorded with who, when and why.
   The kill switch stops every agent and drops every incident to observe-only (L0).
7. **Post-incident review** (under the history) is generated from the audit log.
   **Calibration score** (demo controls) shows attribution precision, correct abstention and
   evidence validity.

**Demo roles:** type any name in "Name"; it is recorded on every approval, answer and
correction. "Viewing as" picks the role (role switching is enough per Section 2; there is no
login).

**Reset the demo data:** stop the API, delete `data/ops.sqlite3` (or point `OPS_DB` at a new
file), and start the API again. The fixtures are read-only, so nothing else needs resetting.

## Using the scenario lab

1. **Pick a practice emergency** (A–H) in the sidebar. Each one is a real fixture from the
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
| R15 | A **bounded agent**, not a chatbot. Each step the planner (language model, rules, or fault replay) calls exactly one allowlisted, read-only tool: `list_changes`, `query_metrics`, `query_logs`, `get_trace`, `propose_attribution`, `propose_plan`, `ask_operator` (NEEDS_REVIEW, the run pauses for a person), `finish`. It never writes incident state. Every step is recorded as a trajectory (input digest, reasoning summary, tool, arguments, result, guardrail decision, duration, tokens) and can be replayed from the audit log after a restart. If the model is down, the run falls back to the rules planner and says so. | `agent/loop.py`, `agent/tools.py`, `agent/trajectory.py`, `adapters/reasoning/agent_planners.py` |
| R16 | Guardrails as code, outside the model. **Input:** instruction-like text in logs, commit messages and span attributes is flagged as evidence and recorded, never followed. **Output:** the reply must parse and every cited id must exist. **Tool:** allowlisted tools and actions only, arguments checked against a schema. **Policy:** no reply can set autonomy or approval; the policy decision comes from code. **Budget:** per-incident limits on steps, tool calls, tokens and time; the same reply three times is a loop; any breach stops the agent and escalates with the trajectory. **Kill switch** drops every incident to L0. | `core/safety/agent_guardrails.py`, `core/safety/injection.py`, `agent/budget.py`, `app/api/agent.py` |
| R12 | Verification records **cause removed** and **symptom resolved** (or **symptom persists**) as separate events after a hold period. In M the agent sees the revert already happened and errors continue, so it proposes a held load-shedding step instead of a second revert. | `core/lifecycle/service.py`, `adapters/telemetry/evidence.py` |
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
`tests/test_architecture.py` enforces this.

```
core/        model, analysis (R1–R3, verify), safety (R4, agent guardrails, input guardrail), lifecycle (R5–R6, R12)
agent/       bounded agent loop, tools, budget, trajectory (R15, R16)
adapters/    telemetry (fixture loader, evidence translator), store (SQLite), remediation (simulated mesh), reasoning (model, rules, fault; agent planners)
app/api/     FastAPI: indicator, incident, summary, AI analysis, run / execute / verify / close, agent, operator console
ui/          React + Vite: operator console and scenario lab (calls the API through /api)
config/      platform.toml: every tunable threshold
fixtures/    organizer scenario data (Part I A–H, corrected readings, Part II)
tests/       unit and acceptance tests
scripts/     command-line reports: r1_report.py, r2_report.py, r3_report.py, safety_report.py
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
| GET/POST | `/platform/controls` | Autonomy level and kill switch |

Optional query parameter: `reading=corrected` (the default, Section 17 readings) or
`reading=part1`.

## Tests

```
python -m unittest discover -s tests -t . -v
```

There are 117 tests. They cover the organizers' acceptance cases in `tests/acceptance/`,
R1–R6, the safety chain, the AI guardrails (every organizer fault), the summary text, the
agent (each guardrail layer, Q, R, P, M, the kill switch, correction reuse, trajectory
replay), detection, R12, calibration and the architecture rule. Each step also has
a command-line report, for example `python scripts/r3_report.py`.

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

## Team

| Member | Built |
|---|---|
| Arafat Rafsun (lead) | Project structure, config and fixture loader. R1 indicator and burn ladder. R2 cause attribution. Part II: bounded agent, guardrails, detection, operator console. |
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
