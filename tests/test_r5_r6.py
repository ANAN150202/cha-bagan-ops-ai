"""R5 + R6 tests: safe idempotent execution with an audit trail, verify before close, escalate not loop."""

import os
import unittest

os.environ["OPS_DB"] = ":memory:"
os.environ["REASONING_ADAPTER"] = "rules"  # deterministic AI step, no network in tests
os.environ["LLM_API_KEY"] = ""

from app.api import incidents as I  # noqa: E402
from app.api import main  # noqa: E402,F401
from core.model.errors import DomainError  # noqa: E402


def events(iid):
    return [e["event_type"] for e in I.get_incident(iid)["history"]]


class R5R6Test(unittest.TestCase):
    def run_for(self, sid):
        st = I.start_run(sid, "corrected", True)
        return st["id"], st["plan"][0]["id"]

    def test_full_chain_a_approve_execute_verify_close(self):
        iid, act = self.run_for("A")
        held = I.execute(iid, act, I.ActBody(actor="arafat"))
        self.assertEqual(held["result"], "needs_approval")
        self.assertIn("farhana", held["reason"])
        self.assertIn("min ago", held["reason"])
        done = I.execute(iid, act, I.ActBody(actor="arafat", approved_by="arafat"))
        self.assertEqual(done["result"], "executed")
        ev = [e for e in done["incident"]["history"] if e["event_type"] == "action_executed"][-1]
        self.assertEqual(ev["actor"], "arafat")
        self.assertTrue(ev["data"]["evidence"])  # the evidence that justified it
        self.assertEqual(ev["data"]["approved_by"], "arafat")
        s = I.verify(iid, I.ActBody(actor="arafat"))
        self.assertTrue(s["verification"]["symptom_resolved"])
        resolved = [e for e in s["history"] if e["event_type"] == "symptom_resolved"][-1]
        self.assertFalse(resolved["data"]["hold_observed"])  # one simulated reading, never a claimed hold
        self.assertEqual(resolved["data"]["samples"], 1)
        self.assertIn("not observed", resolved["note"])
        s = I.close(iid, I.CloseBody(actor="arafat"))
        self.assertEqual(s["status"], "RESOLVED")
        self.assertAlmostEqual(s["closed"]["budget_consumed"], 0.0164, places=3)

    def test_replay_has_no_second_effect_and_is_recorded(self):
        iid, act = self.run_for("A")
        I.execute(iid, act, I.ActBody(actor="a", approved_by="a"))
        again = I.execute(iid, act, I.ActBody(actor="a", approved_by="a"))
        self.assertEqual(again["result"], "replayed")
        self.assertEqual(events(iid).count("action_executed"), 1)
        self.assertEqual(events(iid).count("action_replayed"), 1)

    def test_close_without_verification_is_refused_and_recorded(self):
        iid, _ = self.run_for("A")
        with self.assertRaises(DomainError):
            I.close(iid, I.CloseBody(actor="arafat"))
        last = I.get_incident(iid)["history"][-1]
        self.assertIn("closure refused", last["note"])
        self.assertEqual(I.get_incident(iid)["status"], "PLANNING")

    def test_self_heal_conflict_escalates_g(self):
        iid, act = self.run_for("G")
        r = I.execute(iid, act, I.ActBody(actor="a", approved_by="a"))
        self.assertEqual(r["result"], "refused")
        self.assertIn("argocd", r["reason"])
        self.assertEqual(r["incident"]["status"], "ESCALATED")

    def test_failed_remediation_escalates_instead_of_looping_h(self):
        iid, act = self.run_for("H")
        ev = events(iid)
        self.assertIn("recovery_verified", ev)  # the earlier fix was checked and did not recover
        self.assertEqual(I.get_incident(iid)["status"], "PLANNING")
        r = I.execute(iid, act, I.ActBody(actor="a", approved_by="a"))
        self.assertEqual(r["result"], "refused")
        self.assertEqual(r["incident"]["status"], "ESCALATED")
        bundle = [e for e in r["incident"]["history"] if e["event_type"] == "incident_escalated"][-1]["data"]
        self.assertTrue(bundle["evidence_bundle"]["evidence"])
        self.assertTrue(bundle["evidence_bundle"]["failed_attempts"])

    def test_new_run_keeps_older_history(self):
        first, _ = self.run_for("B")
        before = len(events(first))
        second, _ = self.run_for("B")
        self.assertNotEqual(first, second)
        self.assertEqual(len(events(first)), before)

    def test_history_readable_without_telemetry(self):
        iid, _ = self.run_for("A")
        I._CASES.clear()  # nothing cached: history comes from the store alone
        self.assertTrue(I.get_incident(iid)["history"])

    def test_declined_cause_goes_to_review(self):
        iid, _ = self.run_for("E")
        self.assertEqual(I.get_incident(iid)["status"], "NEEDS_REVIEW")
        self.assertIn("cause_declined", events(iid))

class ObjectiveConsistency(unittest.TestCase):
    def test_severity_follows_the_chosen_objective(self):
        for objective in (None, 0.99):
            ind = main._indicator("corrected", "C", objective)
            inc = main.incident("C", "corrected", None, None, None, None, objective)
            self.assertEqual(inc["objective"], ind["objective"])
            self.assertEqual(inc["severity"] == "SEV-1", ind["page"], objective)


if __name__ == "__main__":
    unittest.main()
