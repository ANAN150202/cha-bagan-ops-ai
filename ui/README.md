# ui (Owner: Jamil)

Operator dashboard, built with Vite + React. It calls the Python API through `/api/...`;
Vite forwards those calls to `http://localhost:8000`.

## Run

Two terminals, both starting in the repo root.

API:

    pip install -r requirements.txt
    python -m uvicorn app.api.main:app --reload --port 8000

Dashboard:

    cd ui
    npm install
    npm run dev

Then open http://localhost:5173.

## What it shows so far (R1)

- Scenario list A-H with PAGE / OK and the user-visible error rate
- Verdict: page or not, and which tiers fire
- Raw vs user-visible error rate, burn rate, error budget used
- Each exclusion: how many requests it removed, the error rate without it, and why
- The four-tier burn ladder with long and short windows
- Cross-check between request rows and metric counters
- Objective and fixture-reading switches (recompute from the same data)

## Still to build

Incident detail (attribution with evidence links, blast radius, ladder plan with safety
reasons, approve/edit/reject, correct the attribution, history), autonomy level and kill
switch, role switcher.
