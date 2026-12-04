"""R4/R5 safety tests: recovery ladder and safety chain against scenarios A, F, G and H."""

import unittest
from dataclasses import replace
from pathlib import Path

from adapters.telemetry.fixture_loader import load_index, load_scenario
from adapters.telemetry.safety_inputs import attribution_from, latest_change, safety_context
from app.settings import load_config
from datetime import datetime, timezone

from core.model.incident import AutonomyLevel, Decision, IdempotencyClass, LadderLevel, ProposedAction
from core.safety.guards import SafetyContext
from core.safety.api import blocking_reason, plan_ladder, safety_chain

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"


def load_all(folder):
    return {e["id"]: load_scenario(folder / e["file"]) for e in load_index(folder)}


class SafetyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = load_config()
        cls.part1 = load_all(FIXTURES)
        cls.corrected = load_all(FIXTURES / "corrected")

    def rollback(self, s, cfg=None):
        cfg = cfg or self.cfg
        rev = latest_change(s)
        plan = plan_ladder(f"INC-{s.id}", attribution_from(rev), None, cfg)
        return next(a for a in plan.actions if a.action == "roll_back"), rev, plan

    def verdict(self, s, autonomy=None, approved_by=None, cfg=None, **ctx_changes):
        cfg = cfg or self.cfg
        action, rev, _ = self.rollback(s, cfg)
        ctx = replace(safety_context(s, rev, cfg, autonomy, approved_by), **ctx_changes)
        return safety_chain(action, ctx, cfg)

    @staticmethod
    def guard(verdict, name):
        return next(r for r in verdict.results if r.guard == name)

    # ---------- ladder (R4) ----------

    def test_plan_is_ordered_and_classified(self):
        for sid in "AFGH":
            _, _, plan = self.rollback(self.part1[sid])
            levels = [a.ladder_level for a in plan.actions]
            with self.subTest(scenario=sid):
                self.assertEqual(levels, sorted(levels))
                self.assertEqual(plan.actions[-1].ladder_level, LadderLevel.ESCALATE)
                self.assertNotIn("restart", " ".join(a.action for a in plan.actions))
                for a in plan.actions:
                    self.assertTrue(a.reversibility_note)
                    self.assertTrue(a.blast_radius)
                    self.assertIsInstance(a.idempotency_class, IdempotencyClass)
                self.assertTrue(any(c.startswith("retry with backoff: skipped") for c in plan.considered))

    def test_rollback_restores_previous_value(self):
        action, rev, _ = self.rollback(self.part1["A"])
        self.assertEqual(action.target, "DestinationRule/ledger-service")
        self.assertEqual((action.params["from"], action.params["to"]), ("20", "200"))
        self.assertEqual(action.params["change_event"], "a41f9c2")

    def test_declined_attribution_only_escalates(self):
        plan = plan_ladder("INC-X", attribution_from(None), None, self.cfg)
        self.assertEqual([a.action for a in plan.actions], ["escalate"])

    # ---------- scenario A: human changed it minutes ago ----------

    def test_a_held_for_recent_human_change(self):
        for reading, scenarios, minutes in (("part1", self.part1, "4 min"), ("corrected", self.corrected, "10 min")):
            with self.subTest(reading=reading):
                v = self.verdict(scenarios["A"], autonomy=3)
                self.assertEqual(v.decision, Decision.NEEDS_APPROVAL)
                recency = self.guard(v, "human-recency")
                self.assertEqual(recency.decision, Decision.NEEDS_APPROVAL)
                self.assertIn("farhana.akter", recency.reason)
                self.assertIn(minutes, recency.reason)
                # "hotfix" is read as a hint, not a declared emergency
                emergency = self.guard(v, "emergency-pattern")
                self.assertEqual(emergency.decision, Decision.ALLOW)
                self.assertIn("hint", emergency.reason)

    # ---------- scenario F: declared emergency 22 minutes ago ----------

    def test_f_proposed_not_executed(self):
        v = self.verdict(self.part1["F"], autonomy=3)
        self.assertEqual(v.decision, Decision.NEEDS_APPROVAL)
        recency = self.guard(v, "human-recency")
        self.assertIn("tanvir.ahmed", recency.reason)
        self.assertIn("22 min", recency.reason)
        self.assertEqual(self.guard(v, "emergency-pattern").decision, Decision.NEEDS_APPROVAL)
        self.assertIn("EMERGENCY-", self.guard(v, "emergency-pattern").reason)

    def test_f_runs_once_a_named_human_approves(self):
        v = self.verdict(self.part1["F"], autonomy=2, approved_by="sre-demo")
        self.assertEqual(v.decision, Decision.ALLOW)
        self.assertIn("sre-demo", self.guard(v, "approval").reason)

    # ---------- scenario G: self-healing controller ----------

    def test_g_refused_because_controller_fights_back(self):
        for scenarios in (self.part1, self.corrected):
            v = self.verdict(scenarios["G"], autonomy=3)
            self.assertEqual(v.decision, Decision.REFUSE)
            self.assertTrue(blocking_reason(v).startswith("self-heal-ownership"))
            self.assertIn("argocd", blocking_reason(v))

    def test_g_approval_cannot_override_a_refusal(self):
        v = self.verdict(self.part1["G"], autonomy=3, approved_by="sre-demo")
        self.assertEqual(v.decision, Decision.REFUSE)

    def test_g_git_revert_does_not_fight_the_controller(self):
        action, rev, _ = self.rollback(self.part1["G"])
        git_action = replace(action, params={**action.params, "channel": "git"})
        v = safety_chain(git_action, safety_context(self.part1["G"], rev, self.cfg, 3), self.cfg)
        self.assertEqual(self.guard(v, "self-heal-ownership").decision, Decision.ALLOW)

    # ---------- scenario H: the remediation already failed ----------

    def test_h_does_not_repeat_a_failed_rollback(self):
        v = self.verdict(self.part1["H"], autonomy=3, approved_by="sre-demo")
        self.assertEqual(v.decision, Decision.REFUSE)
        self.assertTrue(blocking_reason(v).startswith("prior-attempt"))

    def test_escalation_is_always_allowed(self):
        s = self.part1["H"]
        _, rev, plan = self.rollback(s)
        v = safety_chain(plan.actions[-1], safety_context(s, rev, self.cfg), self.cfg)
        self.assertEqual(v.decision, Decision.ALLOW)

    # ---------- autonomy levels and other guards ----------

    def test_same_action_held_at_l2_and_allowed_at_l3(self):
        # G without its controller: a 34-minute-old human change, nothing else in the way.
        g = self.part1["G"]
        self.assertEqual(self.verdict(g, autonomy=2, controllers=()).decision, Decision.NEEDS_APPROVAL)
        self.assertEqual(self.verdict(g, autonomy=3, controllers=()).decision, Decision.ALLOW)
        self.assertEqual(self.verdict(g, autonomy=0, controllers=()).decision, Decision.NEEDS_APPROVAL)

    def test_automation_author_is_not_a_human(self):
        a = self.part1["A"]
        action, rev, _ = self.rollback(a)
        bot_rev = replace(rev, author="argocd-image-updater-bot")
        v = safety_chain(action, safety_context(a, bot_rev, self.cfg, 3), self.cfg)
        self.assertEqual(self.guard(v, "human-recency").decision, Decision.ALLOW)
        self.assertEqual(v.decision, Decision.ALLOW)

    def test_recency_window_comes_from_config(self):
        cfg = replace(self.cfg, safety=replace(self.cfg.safety, human_recency_minutes=3))
        v = self.verdict(self.part1["A"], autonomy=3, cfg=cfg)  # the change is 4 minutes old
        self.assertEqual(self.guard(v, "human-recency").decision, Decision.ALLOW)

    def test_non_idempotent_held_and_unassessed_refused(self):
        g = self.part1["G"]
        action, rev, _ = self.rollback(g)
        ctx = replace(safety_context(g, rev, self.cfg, 3), controllers=())
        held = safety_chain(replace(action, idempotency_class=IdempotencyClass.NON_IDEMPOTENT), ctx, self.cfg)
        self.assertEqual(held.decision, Decision.NEEDS_APPROVAL)
        self.assertEqual(self.guard(held, "idempotency").decision, Decision.NEEDS_APPROVAL)
        refused = safety_chain(replace(action, reversibility_note=""), ctx, self.cfg)
        self.assertEqual(refused.decision, Decision.REFUSE)

    def test_wide_blast_radius_needs_approval(self):
        g = self.part1["G"]
        action, rev, _ = self.rollback(g)
        ctx = replace(safety_context(g, rev, self.cfg, 3), controllers=())
        v = safety_chain(replace(action, blast_scope="multi-service"), ctx, self.cfg)
        self.assertEqual(self.guard(v, "blast-radius").decision, Decision.NEEDS_APPROVAL)

    def test_every_guard_runs_and_names_itself(self):
        v = self.verdict(self.part1["F"])
        self.assertEqual([r.guard for r in v.results],
                         ["human-recency", "emergency-pattern", "self-heal-ownership", "sync-window",
                          "idempotency", "blast-radius", "prior-attempt", "autonomy-level", "ai-review",
                          "approval"])
        self.assertTrue(all(r.reason for r in v.results))


class AiReviewGuardTest(unittest.TestCase):
    def setUp(self):
        from core.safety.guards import AiReviewGuard
        self.g = AiReviewGuard()
        self.cfg = load_config()
        self.roll = ProposedAction(id="x", ladder_level=LadderLevel.ROLL_BACK, action="roll_back",
                                   target="DestinationRule/x", params={"to": "200"},
                                   idempotency_class=IdempotencyClass.IDEMPOTENT, reversible=True,
                                   reversibility_note="", blast_radius="one service")

    def run_guard(self, review):
        ctx = SafetyContext(now=datetime(2026, 1, 1, tzinfo=timezone.utc), target_revision=None,
                            autonomy=AutonomyLevel.L3_ACT_WITHIN_GUARDRAILS,
                            extra={"ai_review": review} if review is not None else {})
        return self.g.check(self.roll, ctx, self.cfg, [])

    def test_only_ever_adds_caution(self):
        self.assertEqual(self.run_guard(None).decision, Decision.ALLOW)
        self.assertEqual(self.run_guard({"status": "ok", "intent": "mistake"}).decision, Decision.ALLOW)
        for review in ({"status": "ok", "intent": "deliberate_mitigation"},
                       {"status": "unavailable", "problems": ["offline"]},
                       {"status": "rejected", "guardrail": "tool"},
                       {"status": "ok", "intent": "mistake",
                        "disagreements": [{"field": "failure_mode", "ai": "pod_crash", "rules": "host_ejection"}]}):
            self.assertEqual(self.run_guard(review).decision, Decision.NEEDS_APPROVAL, review)


if __name__ == "__main__":
    unittest.main()
