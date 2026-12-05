"""Incidents, budgets and history survive a restart (Section 13 additional checks, Section 15 readiness).

Each phase runs in its own Python process on the same database, so nothing can survive in memory."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BEFORE = r'''
import json, time
from app.api import main, agent, operator, custom
def replay(sid):
    w = operator.replay(operator.ReplayBody(scenario=sid, planner="rules", seconds_per_minute=0))
    end = time.time() + 60
    while operator._WATCHES[w["id"]]["status"] in ("watching", "detected") and time.time() < end:
        time.sleep(0.05)
    w = operator._WATCHES[w["id"]]
    run = agent.get_run_or_none(w.get("run_id", ""))
    while run is not None and run.status == "running" and time.time() < end:
        time.sleep(0.05)
    return w, run
replay("X1"); replay("X3"); w, run = replay("I")
if run.plan:
    operator.decide(w["incident"], operator.Decision(actor="tester", decision="approve"))
print(json.dumps({"inbox": [(i["id"], i["status"], (i["agent"] or {}).get("status")) for i in operator.inbox()],
                  "budget": operator.budget()["budget_consumed"], "grade": custom.grade("X1")["agent"]["passed"]}))
'''

AFTER = r'''
import json
from app.api import main, agent, operator, custom
inbox = operator.inbox()
first = operator.incident(inbox[0]["id"])
x3 = agent.get_run_or_none(operator._LINKS["INC-X3-1"])
x3.answer("No other change that I know of.", "tester")  # the paused agent carries on after the restart
print(json.dumps({"inbox": [(i["id"], i["status"], (i["agent"] or {}).get("status")) for i in inbox],
                  "budget": operator.budget()["budget_consumed"], "grade": custom.grade("X1")["agent"]["passed"],
                  "watches": sorted(w["incident"] for w in operator.watches() if w.get("incident")),
                  "agent_on_page": first["agent"] is not None,
                  "x3_after_answer": [x3.status, bool((x3.attribution or {}).get("declined"))],
                  "new_id": operator.replay(operator.ReplayBody(scenario="J", planner="rules", seconds_per_minute=0))["id"]}))
'''


def phase(code: str, env: dict) -> dict:
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=180)
    if out.returncode != 0:
        raise AssertionError(out.stderr[-3000:])
    return json.loads(out.stdout.strip().splitlines()[-1])


class SurvivesRestart(unittest.TestCase):
    def test_console_comes_back_after_a_restart(self):
        tmp = tempfile.mkdtemp()
        env = {**os.environ, "OPS_DB": os.path.join(tmp, "ops.sqlite3"), "OPS_UPLOADS": os.path.join(tmp, "uploads"),
               "LLM_API_KEY": "", "PYTHONPATH": str(ROOT)}
        before = phase(BEFORE, env)
        after = phase(AFTER, env)
        self.assertEqual(len(before["inbox"]), 3)
        self.assertEqual(after["inbox"], before["inbox"])  # same incidents, statuses and agent states
        self.assertAlmostEqual(after["budget"], before["budget"], places=6)
        self.assertTrue(after["grade"])  # the agent's earlier answer is rebuilt, not lost
        self.assertEqual(len(after["watches"]), 3)
        self.assertTrue(after["agent_on_page"])
        self.assertEqual(after["x3_after_answer"], ["finished", True])
        self.assertNotIn(after["new_id"], [w for w in after["watches"]])


if __name__ == "__main__":
    unittest.main()
