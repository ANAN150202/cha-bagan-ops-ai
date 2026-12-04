"""R3 tests: blast radius, internal vs user-visible error rate, retry amplification, severity."""

import unittest
from dataclasses import replace
from pathlib import Path

from adapters.telemetry.fixture_loader import load_index, load_scenario
from adapters.telemetry.safety_inputs import decision_time
from app.settings import load_config
from core.analysis.api import blast_radius, burn_ladder, rank_candidates, severity
from core.model.incident import Severity

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
CFG = load_config()


def load_all(folder):
    return {e["id"]: load_scenario(folder / e["file"]) for e in load_index(folder)}


class R3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readings = {"part1": load_all(FIXTURES), "corrected": load_all(FIXTURES / "corrected")}

    def radius(self, reading, sid, cfg=CFG):
        s = self.readings[reading][sid]
        return blast_radius(s.requests, s.metrics, s.logs, s.spans, s.context, s.window, cfg, reading)

    def sev(self, reading, sid, cfg=CFG):
        s = self.readings[reading][sid]
        r = self.radius(reading, sid, cfg)
        burn = burn_ladder(s.requests, cfg.edge_service, s.window, cfg)
        cause = rank_candidates(s.metrics, s.logs, s.spans, s.revisions, cfg, decision_time(s), reading)[0]
        return severity(burn, r, cause)

    def test_retry_amplification_from_counters_part1(self):
        r = self.radius("part1", "D")
        self.assertAlmostEqual(r.user_visible_error_rate, 0.04)
        self.assertAlmostEqual(r.internal_error_rate, 0.12)
        self.assertAlmostEqual(r.retry_amplification, 3.0)
        self.assertEqual(r.counters["upstream_rq_retry"], 2400)
        self.assertEqual(r.counters["upstream_rq_total"], 32400)
        self.assertIn("MET-D2", r.counter_refs)

    def test_retry_amplification_corrected_reading(self):
        r = self.radius("corrected", "D")
        self.assertAlmostEqual(r.internal_error_rate, 3600 / 32400)  # 11.1%
        self.assertAlmostEqual(r.retry_amplification, 3.0)  # attempts per failed request
        self.assertAlmostEqual(r.load_amplification, 32400 / 30000, places=4)  # 1.08x

    def test_budget_charged_on_user_visible_rate_only(self):
        for reading in self.readings:
            r = self.radius(reading, "D")
            with self.subTest(reading=reading):
                self.assertAlmostEqual(r.budget_charged_rate, 0.04)
                self.assertEqual(r.user_visible_errors, 1200)

    def test_crashed_pod_is_sev2_with_pod_named(self):
        for reading in self.readings:
            r = self.radius(reading, "E")
            sev, why = self.sev(reading, "E")
            with self.subTest(reading=reading):
                self.assertEqual(sev, Severity.SEV_2)
                self.assertIn("payments-api-7d9f8c6b5-x4k2p", why)
                self.assertEqual(r.scope, "replica")
                self.assertEqual(r.pod, "payments-api-7d9f8c6b5-x4k2p")
                self.assertTrue(any("5 of 6 replicas" in n for n in r.notes))

    def test_sev1_shows_the_page_threshold(self):
        for sid in "ADFGH":
            sev, why = self.sev("corrected", sid)
            with self.subTest(scenario=sid):
                self.assertEqual(sev, Severity.SEV_1)
                self.assertIn("page threshold", why)
                self.assertIn("14.4x", why)

    def test_canary_failure_is_sev2_not_a_page(self):
        sev, why = self.sev("corrected", "B")
        r = self.radius("corrected", "B")
        self.assertEqual(sev, Severity.SEV_2)
        self.assertIn("canary", why)
        self.assertLess(r.user_visible_error_rate, 0.001)
        self.assertGreater(r.internal_error_rate, 0.1)  # loud inside, quiet for users

    def test_affected_set_follows_the_failing_call_only(self):
        r = self.radius("corrected", "A")
        self.assertEqual(r.services, ["gateway-edge", "payments-api", "ledger-service"])
        self.assertEqual(r.user_visible_requests, 30000)
        left_out = " ".join(r.not_affected)
        for svc in ("kyc-service", "fx-rates-service", "settlement-service", "notification-service"):
            self.assertIn(svc, left_out)
        self.assertIn("healthy", r.roles["ledger-service"])

    def test_routes_listed_with_user_visible_counts(self):
        r = self.radius("corrected", "A")
        self.assertEqual(set(r.routes), {"/v1/payments/charge", "/v1/payments/status", "/v1/payments/refund"})
        self.assertEqual(sum(x.requests for x in r.route_impact), r.user_visible_requests)
        self.assertEqual(sum(x.errors for x in r.route_impact), r.user_visible_errors)

    def test_rate_limiting_stays_at_the_edge(self):
        r = self.radius("corrected", "C")
        self.assertEqual(r.services, ["gateway-edge"])
        self.assertTrue(any("shed by the mesh" in n for n in r.notes))

    def test_severity_follows_the_burn_assumption_not_the_error_count(self):
        # C's 9,000 shed 429s never raise severity on their own; with no long-window
        # history assumed, its 0.5% stays below every page threshold.
        cfg = replace(CFG, burn_assumption="no-data")
        sev, _ = self.sev("corrected", "C", cfg)
        self.assertNotEqual(sev, Severity.SEV_1)


if __name__ == "__main__":
    unittest.main()
