"""Operator console: replayed telemetry is detected (not picked), lands in the inbox, the manager
sees the budget, and the post-incident review and calibration come from the audit log (R12, R14)."""

from __future__ import annotations

import os
import tempfile
import time
import unittest

os.environ["OPS_DB"] = os.path.join(tempfile.mkdtemp(), "operator-test.sqlite3")
os.environ["LLM_API_KEY"] = ""

from app.api import main  # noqa: E402,F401
from app.api import incidents, operator  # noqa: E402


def replay(sid):
    w = operator.replay(operator.ReplayBody(scenario=sid, planner="rules", seconds_per_minute=0))
    end = time.time() + 30
    while operator._WATCHES[w["id"]]["status"] in ("watching", "detected") and time.time() < end:
        time.sleep(0.05)
    w = operator._WATCHES[w["id"]]
    run = operator.agent_api.get_run_or_none(w.get("run_id", ""))
    while run is not None and run.status == "running" and time.time() < end:
        time.sleep(0.05)
    return w


class Detection(unittest.TestCase):
    def test_a_is_detected_from_the_replay_and_opened(self):
        w = replay("A")
        self.assertEqual(w["status"], "done")
        self.assertIn("page line", w["reason"])
        ids = [i["id"] for i in operator.inbox()]
        self.assertIn(w["incident"], ids)

    def test_e_quiet_edge_but_failing_replica_is_detected(self):
        w = replay("E")
        self.assertIn("replica", w["reason"])

    def test_n_latency_fires_without_availability(self):
        w = replay("N")
        self.assertIn("latency", w["reason"])

    def test_advanced_plan_needs_a_person_and_review_is_generated(self):
        w = replay("Q")
        item = next(i for i in operator.inbox() if i["id"] == w["incident"])
        self.assertEqual(item["status"], "AWAITING_DECISION")
        out = operator.decide(w["incident"], operator.Decision(actor="arafat", decision="approve"))
        self.assertEqual(out["incident"]["status"], "ACTION_RECORDED")
        review = operator.review(w["incident"])
        self.assertEqual(review["cause"]["change"]["field"], "trafficPolicy.connectionPool.tcp.maxConnections")
        self.assertIn("arafat", review["people"])

    def test_budget_lists_consuming_incidents(self):
        replay("A")
        b = operator.budget()
        self.assertLess(b["budget_remaining"], 1)
        self.assertTrue(b["incidents"])


class CauseAndSymptom(unittest.TestCase):
    def test_r12_cause_and_symptom_recorded_separately(self):
        opened = incidents.start_run("A", "corrected", True)
        iid = opened["id"]
        action = opened["plan"][0]["id"]
        incidents.execute(iid, action, incidents.ActBody(actor="arafat", approved_by="arafat"))
        state = incidents.verify(iid, incidents.ActBody(actor="arafat"))
        kinds = [h["event_type"] for h in state["history"]]
        self.assertIn("cause_removed", kinds)
        self.assertTrue("symptom_resolved" in kinds or "symptom_persists" in kinds)


class Calibration(unittest.TestCase):
    def test_calibration_scores_against_published_answers(self):
        c = operator.calibration(run_rules=True)
        self.assertEqual(c["attribution_precision"], 1.0)
        self.assertEqual(c["correct_abstention_rate"], 1.0)
        self.assertEqual(c["evidence_path_validity"], 1.0)


if __name__ == "__main__":
    unittest.main()
