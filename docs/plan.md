# Build plan

Code freeze: 5 Dec, 8:00 AM. Goal: R1-R6 complete on scenarios A-H first, then the best extras.

## Timeline

| Time | Goal |
|---|---|
| Now to 5:30 PM | Checkpoint 1: explain the problem, show the structure and owners, everyone pushes a commit |
| 5:30 to 6:00 | Adil and Jamil agree the API response shapes; Jamil mocks them |
| 6:00 to 8:00 | Everyone builds their own part against fixtures and acceptance numbers |
| 8:00 to 9:00 | Adil connects the pipeline: scenario A end to end through the API |
| 9:00 to 10:00 | Jamil connects the UI; run all eight scenarios and fix |
| 10:00 PM | Checkpoint 2: A-H visible in the UI; A runs replay, cause, held, approve, fix, verify, close |
| After 10 PM | AI quality, UI polish, then extras: R12, R16, R15, R14 report |
| 5:00 to 8:00 AM | Feature freeze, bug fixes only, demo rehearsal, backup video, README |

## Done means

| Owner | Done when |
|---|---|
| Arafat | A-D indicator and burn match `tests/acceptance/cases-part1.json` from both request rows and metrics; changing the objective recomputes; A, F, G attribute maxConnections 200 -> 20 with commit and evidence; older revision ruled out; decline works |
| Shihab | Failure modes classified; D amplification x3; E is SEV-2 naming the pod; ladder ordered, never restart first; A held (human 4 min ago), F refused (EMERGENCY-, 22 min), G refused (self-heal); AI output validated, fallback to rules; pretend mesh behaves for G and H |
| Adil | Incidents, history and idempotency keys survive restart; transitions enforced; closure without verification refused and recorded; replay returns original outcome and is recorded; all actions work through the API |
| Jamil | Scenario buttons, incident detail (indicator, exclusions, burn tiers, cause and evidence, severity, plan and guard reasons, actions, history), role switcher; verify reports recovered or not; docs drafted |

## Scenario owners

| Scenario | Checks it |
|---|---|
| A | everyone (main demo) |
| B, C, D | Arafat |
| E | Shihab |
| F, G | Shihab |
| H | Adil and Shihab |

## Decisions

- Fixture reading: corrected by default, switchable to Part I, and shown on screen.
- Model access: free key from a hosted provider, rules adapter as fallback.
