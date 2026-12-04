"""R1 tests: indicator, exclusions, burn ladder and budget against the organizers' answer key."""

import json
import unittest
from dataclasses import replace
from pathlib import Path

from adapters.telemetry.fixture_loader import load_index, load_scenario
from app.settings import load_config
from core.analysis.api import burn_ladder, compute_sli, compute_sli_from_metrics
from core.model.config import Objective
from core.model.errors import DomainError

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
CASES = {c["id"]: c for c in json.loads(
    (ROOT / "tests" / "acceptance" / "cases-part1.json").read_text(encoding="utf-8"))["cases"]}
EDGE = "gateway-edge"


def load_all(folder):
    return {e["id"]: load_scenario(folder / e["file"]) for e in load_index(folder)}


class R1Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = load_config()
        cls.part1 = load_all(FIXTURES)
        cls.corrected = load_all(FIXTURES / "corrected")

    def sli(self, s, cfg=None):
        return compute_sli(s.requests, EDGE, s.window, cfg or self.cfg)

    # ---------- request path vs answer key ----------

    def test_user_visible_counts_part1(self):
        for sid, case in CASES.items():
            if "user_visible" not in case:
                continue
            with self.subTest(scenario=sid):
                r = self.sli(self.part1[sid])
                self.assertEqual(r.total, case["user_visible"]["total"])
                self.assertEqual(r.total - r.good, case["user_visible"]["errors"])
                self.assertAlmostEqual(1 - r.sli, case["user_visible"]["error_rate"], places=3)

    def test_excluded_counts_per_rule(self):
        for sid, case in CASES.items():
            if "excluded" not in case:
                continue
            with self.subTest(scenario=sid):
                removed = {e.rule: e.removed for e in self.sli(self.part1[sid]).exclusions}
                self.assertEqual(removed, case["excluded"])

    def test_single_window_burn_part1(self):
        for sid, case in CASES.items():
            if "user_visible" not in case:
                continue
            with self.subTest(scenario=sid):
                b = burn_ladder(self.part1[sid].requests, EDGE, self.part1[sid].window, self.cfg)
                self.assertAlmostEqual(b.single_window_burn, case["user_visible"]["burn_rate"], places=1)

    def test_corrected_reading_b(self):
        exp = CASES["B"]["corrected"]
        s = self.corrected["B"]
        r = self.sli(s)
        removed = {e.rule: e.removed for e in r.exclusions}
        self.assertEqual(removed["canary-route"], exp["excluded"]["canary-route"])
        self.assertEqual((r.total - r.good, r.total), (exp["user_visible"]["errors"], exp["user_visible"]["total"]))
        b = burn_ladder(s.requests, EDGE, s.window, self.cfg)
        self.assertAlmostEqual(b.single_window_burn, exp["user_visible"]["burn_rate"], places=1)

    def test_sli_without_each_rule(self):
        # B: without the canary rule we would report the raw 14.2% again.
        r = self.sli(self.part1["B"])
        canary = next(e for e in r.exclusions if e.rule == "canary-route")
        self.assertAlmostEqual(1 - canary.sli_without_rule, 0.142, places=3)
        self.assertIn("4,080", canary.explanation)
        self.assertAlmostEqual(r.raw_error_rate, 0.142, places=3)

    # ---------- metric path ----------

    def test_metric_path_matches_request_path(self):
        for reading, scenarios in (("part1", self.part1), ("corrected", self.corrected)):
            for sid, s in scenarios.items():
                with self.subTest(reading=reading, scenario=sid):
                    req = self.sli(s)
                    met = compute_sli_from_metrics(s.metrics, EDGE, s.window, self.cfg)
                    self.assertEqual((met.total, met.good), (req.total, req.good))
                    self.assertEqual({e.rule: e.removed for e in met.exclusions},
                                     {e.rule: e.removed for e in req.exclusions})

    # ---------- ladder, budget, configuration ----------

    def test_a_pages_and_b_does_not(self):
        a, b = self.corrected["A"], self.corrected["B"]
        self.assertEqual(burn_ladder(a.requests, EDGE, a.window, self.cfg).firing_tiers, [1, 2, 3, 4])
        self.assertEqual(burn_ladder(b.requests, EDGE, b.window, self.cfg).firing_tiers, [])

    def test_clean_prior_assumption_from_errata(self):
        # Section 17 item 5: with a clean prior 55 minutes, the 1-hour burn is 11.8x, below 14.4x.
        cfg = replace(self.cfg, burn_assumption="clean-prior")
        a = self.part1["A"]
        res = burn_ladder(a.requests, EDGE, a.window, cfg)
        tier1 = res.tiers[0]
        self.assertAlmostEqual(tier1.long_burn, 11.8, places=1)
        self.assertAlmostEqual(tier1.short_burn, 142, places=0)
        self.assertFalse(tier1.firing)
        self.assertTrue(any("clean-prior" in n for n in res.assumptions))

    def test_budget_matches_appendix_c(self):
        # 4,260 failures out of a 259,200-failure budget = 1.64% consumed.
        a = self.part1["A"]
        res = burn_ladder(a.requests, EDGE, a.window, self.cfg)
        self.assertAlmostEqual(res.budget_consumed, 0.0164, places=4)
        self.assertAlmostEqual(res.budget_remaining, 0.9836, places=4)

    def test_changing_objective_recomputes_from_same_data(self):
        a = self.part1["A"]
        cfg99 = replace(self.cfg, default_objective=Objective(0.99, 30))
        res = burn_ladder(a.requests, EDGE, a.window, cfg99)
        self.assertAlmostEqual(res.single_window_burn, 14.2, places=1)
        self.assertEqual(res.firing_tiers, [2, 3, 4])  # 14.2x is just under tier 1's 14.4x

    def test_switching_a_rule_off_changes_the_indicator(self):
        b = self.part1["B"]
        cfg = replace(self.cfg, exclusions={**self.cfg.exclusions, "canary-route": False})
        r = self.sli(b, cfg)
        self.assertAlmostEqual(1 - r.sli, 0.142, places=3)
        self.assertNotIn("canary-route", [e.rule for e in r.exclusions])

    # ---------- bad input ----------

    def test_off_edge_and_unknown_services_refused(self):
        a = self.part1["A"]
        with self.assertRaises(DomainError):
            compute_sli(a.requests, "settlement-service", a.window, self.cfg)
        with self.assertRaises(DomainError):
            compute_sli(a.requests, "payments", a.window, self.cfg)  # no near matches

    def test_unknown_rule_in_config_refused(self):
        a = self.part1["A"]
        cfg = replace(self.cfg, exclusions={"canary": True})
        with self.assertRaises(DomainError):
            self.sli(a, cfg)


if __name__ == "__main__":
    unittest.main()
