# CHA-BAGAN OPS AI

An incident commander for a service mesh. When users start seeing errors, it works out
whether someone should be woken up, what caused it, how far it reaches, and what fix is
safe to run. It runs that fix only when the safety checks allow it, then proves the fix
worked before it lets anyone close the incident.

**Pipeline:** Observe → Attribute → Decide → Remediate → Verify.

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

No API key is needed. The audit history is saved in `data/ops.sqlite3`, which is created
on first run and is gitignored. Set `OPS_DB` to use a different file.

## Using the dashboard

1. **Pick a practice emergency** (A–H) in the sidebar. Each one is a real fixture from the
   organizers, and each has a one-line hint saying what went wrong.
2. **Read the banner.** It says, in plain language, what is happening, why, what the tool
   recommends, and the one thing you should do next.
3. **Tab 1, "Is it burning?"** This tab shows the error rate users actually saw, the burn
   rate, the four-tier alarm ladder, and what was excluded from the count and why.
4. **Tab 2, "How bad, what broke, is it safe to fix?"** This tab shows the blast radius
   and severity, and the change that caused the problem, with its evidence. It also shows
   the recovery ladder, with the verdict and reason from every safety check.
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

- **Decisions come from explainable evidence rules, not from a language model.** Every
  verdict on the page (page or not, the cause, the severity, the safety outcome) traces
  back to numbers and records in the fixtures, and the reason is shown next to it. When
  the evidence does not support a single cause, the tool says so instead of inventing one.
- **Guardrails sit outside any model.** The safety chain is plain code that runs before
  every action, so no generated text can talk the system into an unsafe change. Text from
  logs and commit messages is treated as data and never as an instruction.
- **Humans stay in the loop.** Risky actions wait for approval. Refusals cannot be
  overridden from the page, only escalated with the evidence.
- **Room for a model:** the reasoning adapter is a port (`adapters/reasoning/`,
  `REASONING_ADAPTER` in `.env.example`). Only the rules adapter is used today; the model
  adapter is a placeholder. A model would add explanations only. The rules and the
  safety chain would still decide.

## Architecture

Hexagonal: `core/` is pure Python (standard library only) and knows nothing about files,
HTTP or databases. It talks to the outside through ports, and `adapters/` implement them.
`tests/test_architecture.py` enforces this.

```
core/        model, analysis (R1–R3, verify), safety (R4), lifecycle (R5–R6)
adapters/    telemetry (fixture loader), store (SQLite), remediation (simulated mesh), reasoning
app/api/     FastAPI: indicator, incident, summary, run / execute / verify / close
ui/          React + Vite dashboard (calls the API through /api)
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

Optional query parameter: `reading=corrected` (the default, Section 17 readings) or
`reading=part1`.

## Tests

```
python -m unittest discover -s tests -t . -v
```

There are 88 tests. They cover the organizers' acceptance cases in `tests/acceptance/`,
R1–R6, the safety chain, the summary text and the architecture rule. Each step also has
a command-line report, for example `python scripts/r3_report.py`.

## Assumptions and known limits

- **Burn over long windows:** the fixtures cover 5 minutes, but the ladder's windows run
  up to 3 days. We assume the observed rate is sustained (Part I, Appendix C). This is why
  C pages. The "clean-prior" reading (Section 17 item 5) can be chosen in
  `config/platform.toml` (`long_window_assumption`).
- **The mesh is simulated.** After-fix numbers come from replaying the scenario window
  with the attributed mechanism removed.
- **Scope today is Part I (A–H), R1–R6.** The Part II fixtures (I–R) are included but not
  wired into the dashboard. Folders such as `agent/`, `app/worker/`, `core/pipeline/`,
  `core/learn/` and `adapters/remediation/git_pr.py` are placeholders for Part II.
- **The model reasoning adapter is a placeholder.** See "Our AI approach".
- There is a single operator and no login or role switcher.

## Team

| Member | Built |
|---|---|
| Arafat Rafsun (lead) | Project structure, config and fixture loader. R1 indicator and burn ladder. R2 cause attribution. |
| Md Shihab Uddin | Failure-mode classifier. R4 recovery ladder and safety checks. R3 blast radius and severity. Simulated mesh. |
| Adilur Rahman | API endpoints. R5/R6 incident lifecycle, SQLite audit store and run endpoints. Plain-language summary. |
| Jamil Ahmed | Dashboard: R1 view, cause and plan view, impact card, verify step and fix-and-prove view, summary banner, tooltips and guided steps. Verify check. |

The commit history shows who wrote each part.

## Attribution

- AI-assisted development. We reviewed all of the code and can explain it.
- The scenario fixtures and acceptance cases are from the organizers' challenge
  repository: https://github.com/LotifurShabbir/pset_final
- Libraries: FastAPI and Uvicorn (API), React and Vite (dashboard). The core uses only
  the Python standard library.
