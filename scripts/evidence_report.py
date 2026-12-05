"""Measure the results quoted in docs/evidence.md and save them as raw JSON with a timestamp.

Runs in a throwaway database and uploads folder, so the operator console's data is not touched.
Uses the rules agent (deterministic, no API key). Incident files in data/test-incidents/ are
included when present; generated incidents use fixed seeds so anyone can reproduce them.

Run from the repo root:
    python scripts/evidence_report.py                         # prints the JSON
    python scripts/evidence_report.py --out docs/evidence/run.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_TMP = tempfile.mkdtemp(prefix="evidence-")
os.environ["OPS_DB"] = os.path.join(_TMP, "evidence.sqlite3")
os.environ["OPS_UPLOADS"] = os.path.join(_TMP, "uploads")
os.environ["LLM_API_KEY"] = ""
os.environ["REASONING_ADAPTER"] = "rules"

from app.api import agent, custom, operator  # noqa: E402
from app.api import main as api_main  # noqa: E402,F401
from app.api.main import _attribution, _indicator  # noqa: E402
from adapters.telemetry.synthetic import build, random_recipe  # noqa: E402

SEEDS = (3, 11, 29)


def replay(sid: str):
    w = operator.replay(operator.ReplayBody(scenario=sid, planner="rules", seconds_per_minute=0))
    end = time.time() + 60
    while operator._WATCHES[w["id"]]["status"] in ("watching", "detected") and time.time() < end:
        time.sleep(0.05)
    w = operator._WATCHES[w["id"]]
    run = agent.get_run_or_none(w.get("run_id", ""))
    while run is not None and run.status == "running" and time.time() < end:
        time.sleep(0.05)
    if run is not None and run.status == "needs_review":
        run.answer("No other change that I know of.", "evidence-script")
    return w, run


def run_incident(sid: str, label: str) -> dict:
    t = time.time()
    w, run = replay(sid)
    g = custom.grade(sid)
    return {"incident": label, "id": sid, "detector": w["status"], "trigger": w.get("reason"),
            "engine_passed": g.get("engine", {}).get("passed"), "agent_passed": (g.get("agent") or {}).get("passed"),
            "agent_steps": len(run.steps) if run else None, "seconds": round(time.time() - t, 2)}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", help="write the JSON here as well")
    args = p.parse_args()
    t0 = time.time()
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip())
    except OSError:
        commit, dirty = "unknown", None
    out: dict = {"measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "commit": commit, "uncommitted_changes": dirty,
                 "environment": {"os": platform.platform(), "python": platform.python_version()},
                 "agent": "rules", "seeds": list(SEEDS)}

    out["r1"] = []
    for sid in "ABCDEFGH":
        i = _indicator("corrected", sid, None)
        r = i["requests"]
        removed = {e["rule"]: e["removed"] for e in r["exclusions"]}
        out["r1"].append({"scenario": sid, "edge_rows": r["total"] + sum(removed.values()), "counted": r["total"],
                          "removed": removed, "user_error_rate": round(r["user_error_rate"], 5),
                          "raw_error_rate": round(r["raw_error_rate"], 5), "tiers_firing": i["burn"]["firing_tiers"],
                          "metric_path_agrees": i["metrics"]["agrees"]})

    out["incidents"] = []
    for f in sorted((ROOT / "data" / "test-incidents").glob("*.json")):
        m = custom.upload_bytes(f.read_bytes())
        out["incidents"].append(run_incident(m["id"], f.name))
    for seed in SEEDS:
        m = custom._register(build(random_recipe(f"G{seed}", seed)), "generated")
        out["incidents"].append(run_incident(m["id"], f"generated seed {seed}"))

    base = random_recipe("G3", 3)
    reph = []
    for i, mode in enumerate(("deadline_exceeded", "pool_overflow", "host_ejection")):
        data = build({**base, "id": f"RPH{i}", "mode": mode})
        m = custom._register(data, "generated")
        a = _attribution("corrected", m["id"])[0]
        reph.append({"title": data["title"], "fault": mode, "cause": None if a.declined else f"{a.object_kind}/{a.object_name} {a.field}",
                     "matches_key": (not a.declined) and f"{a.object_kind}/{a.object_name}" == data["expected"]["object"]})
    out["rephrasing"] = reph

    c = operator.calibration(run_rules=True)
    out["calibration"] = {k: v for k, v in c.items() if k != "runs"}
    out["calibration"]["runs"] = [{"scenario": r["scenario"], "planner": r["planner"], "correct": r["correct"]} for r in c["runs"]]
    out["seconds"] = round(time.time() - t0, 1)

    text = json.dumps(out, indent=1, default=str)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
