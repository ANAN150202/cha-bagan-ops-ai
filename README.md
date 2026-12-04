# CHA-BAGAN OPS AI

Incident commander for a service mesh: Observe, Attribute, Decide, Remediate, Verify.
Built by Team CareCoders for the MU AI Builders Hackathon 2026.

Status: scaffold. Shared types, ports, config, fixture loader and tests are in place.

## Run the tests

Requires Python 3.11 or newer. No packages needed yet.

```
python -m unittest discover -s tests -t . -v
```

## Fixtures

`fixtures/` holds the organizers' scenario data, copied from the challenge
repository (https://github.com/LotifurShabbir/pset_final): Part I scenarios A-H,
`corrected/` (Section 17 readings), `advanced/` (I-Q) and `agentic/` (R).
`tests/acceptance/` holds the organizers' acceptance cases, used by our tests.

## Layout

See `docs/modules.md` for the module map and interfaces.
