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

## What it shows

- Sidebar: practice emergencies A-H, each with a one-line hint, PAGE / OK and the user-visible error rate
- Banner: what is happening, why, what we recommend, and what to do next
- Tab 1 (R1): raw vs user-visible error rate, burn rate, error budget used, each exclusion and why, the four-tier burn ladder, the row/counter cross-check
- Tab 2 (R2-R4): blast radius and severity, the attributed change with evidence, the recovery ladder with every safety check's verdict and reason
- Tab 3 (R5-R6): guided Execute, Verify, Close; approval for held actions; replay of a repeated request; the audit history
- Tooltips on technical terms; objective and fixture-reading switches (recompute from the same data)

## Not built yet

Autonomy level and kill switch, role switcher, correcting an attribution from the page.
