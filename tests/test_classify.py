"""R2 failure-mode classifier tests: every scenario's 503/429 read as the right failure mode."""

import unittest
from pathlib import Path

from adapters.telemetry.fixture_loader import load_index, load_scenario
from core.analysis.classify import classify, service_from_cluster
from core.model.incident import FailureMode

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"

EXPECTED = {
    "A": FailureMode.POOL_OVERFLOW,
    "B": FailureMode.UPSTREAM_ERROR,
    "C": FailureMode.RATE_LIMITED,
    "D": FailureMode.RETRY_LIMIT,
    "E": FailureMode.POD_CRASH,
    "F": FailureMode.POOL_OVERFLOW,
    "G": FailureMode.POOL_OVERFLOW,
    "H": FailureMode.HOST_EJECTION,
}


def load_all(folder):
    return {e["id"]: load_scenario(folder / e["file"]) for e in load_index(folder)}


class ClassifyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readings = {"part1": load_all(FIXTURES), "corrected": load_all(FIXTURES / "corrected")}

    def c(self, reading, sid):
        s = self.readings[reading][sid]
        return classify(s.metrics, s.logs, s.spans, reading)

    def test_every_scenario_gets_its_failure_mode(self):
        for reading in self.readings:
            for sid, mode in EXPECTED.items():
                with self.subTest(reading=reading, scenario=sid):
                    self.assertEqual(self.c(reading, sid).mode, mode)

    def test_overflowing_pool_is_not_a_down_upstream(self):
        a, h = self.c("corrected", "A"), self.c("corrected", "H")
        self.assertEqual((a.upstream, a.upstream_healthy), ("ledger-service", True))
        self.assertEqual((h.upstream, h.upstream_healthy), ("ledger-service", False))
        self.assertIn("not down", a.explanation)
        self.assertEqual(a.reporter, "payments-api")

    def test_distinguishing_metric_follows_the_reading(self):
        part1 = [e.ref_id for e in self.c("part1", "A").distinguishing]
        corrected = [e.ref_id for e in self.c("corrected", "A").distinguishing]
        self.assertEqual(part1, ["MET-A3", "MET-A4"])  # upstream_cx_overflow first
        self.assertEqual(corrected, ["MET-A4", "MET-A3"])  # upstream_rq_pending_overflow counts the 503s
        self.assertIn("counts the 503s", self.c("corrected", "A").distinguishing[0].note)

    def test_canary_subset_and_crashed_pod_are_named(self):
        self.assertEqual(self.c("corrected", "B").subset, "canary")
        e = self.c("corrected", "E")
        self.assertEqual(e.pod, "payments-api-7d9f8c6b5-x4k2p")

    def test_rate_limit_is_its_own_case(self):
        c = self.c("part1", "C")
        self.assertEqual(c.reporter, "gateway-edge")
        self.assertIsNone(c.upstream)

    def test_evidence_of_every_kind_for_the_main_scenarios(self):
        for sid in "ABCF":
            c = self.c("corrected", sid)
            with self.subTest(scenario=sid):
                for kind in ("metric", "log", "span"):
                    self.assertTrue(c.evidence(kind), f"no {kind} signal")

    def test_nothing_to_read_is_unknown(self):
        self.assertEqual(classify([], [], []).mode, FailureMode.UNKNOWN)

    def test_cluster_name_parsing(self):
        self.assertEqual(service_from_cluster("outbound|8080||ledger-service.payments.svc.cluster.local"),
                         "ledger-service")
        self.assertIsNone(service_from_cluster("ledger-service"))
        self.assertIsNone(service_from_cluster(None))


if __name__ == "__main__":
    unittest.main()
