"""Fixture loader tests against the organizers' fixtures and acceptance cases.

These check only that the loader reads every record correctly (row counts, flags,
ids, timestamps, context). Computing the SLI itself is tested by module C.
"""

import json
import tempfile
import unittest
from datetime import timezone
from pathlib import Path

from adapters.telemetry.fixture_adapter import FixtureTelemetry
from adapters.telemetry.fixture_loader import FixtureError, load_index, load_scenario, load_scenario_by_id

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
CASES = json.loads((ROOT / "tests" / "acceptance" / "cases-part1.json").read_text(encoding="utf-8"))["cases"]


class OrganizerFixturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loaded = {e["id"]: load_scenario(FIXTURES / e["file"]) for e in load_index(FIXTURES)}
        cls.corrected = {e["id"]: load_scenario(FIXTURES / "corrected" / e["file"])
                         for e in load_index(FIXTURES / "corrected")}

    def test_all_part1_scenarios_load(self):
        self.assertEqual(sorted(self.loaded), list("ABCDEFGH"))
        self.assertEqual(sorted(self.corrected), list("ABCDEFGH"))

    def test_raw_counts_match_acceptance_cases(self):
        for case in CASES:
            with self.subTest(scenario=case["id"]):
                s = self.loaded[case["id"]]
                self.assertEqual(len(s.requests), case["requests"])
                self.assertEqual(sum(r.outcome == "error" for r in s.requests), case["raw_errors"])

    def test_flag_counts_match_acceptance_cases(self):
        # Rows carrying each exclusion flag. Rule logic belongs to module C; this checks the flags load.
        for case in CASES:
            if "excluded" not in case:
                continue
            with self.subTest(scenario=case["id"]):
                reqs = self.loaded[case["id"]].requests
                self.assertEqual(sum(r.is_canary for r in reqs), case["excluded"]["canary-route"])
                self.assertEqual(sum(r.mesh_rejected for r in reqs), case["excluded"]["mesh-local-rate-limit"])
                self.assertEqual(sum(r.attempt_number > 1 for r in reqs), case["excluded"]["retried-attempt"])

    def test_ids_and_utc_timestamps(self):
        a = self.loaded["A"]
        self.assertEqual(a.requests[0].id, "REQ-00001")
        self.assertEqual(a.requests[-1].id, "REQ-30000")
        self.assertEqual(a.requests[0].timestamp.tzinfo, timezone.utc)
        self.assertEqual(a.requests[0].timestamp.isoformat(), "2026-12-02T20:00:00+00:00")  # 02:00 BST

    def test_context_facts_load(self):
        self.assertEqual(self.loaded["A"].context["declared_emergency_pattern"], "^EMERGENCY-")
        self.assertEqual(self.loaded["B"].context["active_canary_routes"][0]["weight_percent"], 13.6)
        self.assertEqual(len(self.loaded["E"].context["pods"]["payments-api"]), 6)
        self.assertTrue(self.corrected["A"].reading.startswith("corrected"))
        self.assertTrue(self.corrected["A"].revisions[-1].synced_at)  # merge and sync times recorded

    def test_self_heal_only_in_g(self):
        for sid, s in self.loaded.items():
            with self.subTest(scenario=sid):
                t = FixtureTelemetry(s)
                self.assertEqual(t.self_heal_enabled("infra/mesh", "destinationrules/ledger-service.yaml"),
                                 sid == "G")

    def test_metric_path_present(self):
        a = self.loaded["A"]
        t = FixtureTelemetry(a)
        total = t.series("http_requests_total", a.window)
        self.assertTrue(total)
        self.assertEqual(total[0].value, 30000)

    def test_lookup_by_exact_id_only(self):
        self.assertEqual(load_scenario_by_id(FIXTURES, "A").id, "A")
        with self.assertRaises(FixtureError):
            load_scenario_by_id(FIXTURES, "a")  # no near matches


class BadInputTest(unittest.TestCase):
    def write(self, data):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return tmp.name

    def base(self):
        return {"scenario": "Z", "title": "test",
                "window": {"start": "2026-12-03T02:00:00+06:00", "end": "2026-12-03T02:05:00+06:00"},
                "request_observations": {"columns": ["timestamp", "route", "service", "outcome",
                                                     "attempt_number", "is_canary", "mesh_rejected"],
                                         "rows": [[0, "/r", "payments-api", "success", 1, False, False]]}}

    def test_verbose_form_accepted(self):
        data = self.base()
        data["request_observations"] = [{"id": "REQ-00001", "timestamp": "2026-12-03T02:00:00+06:00",
                                         "route": "/r", "service": "payments-api", "outcome": "success",
                                         "attempt_number": 1, "is_canary": False, "mesh_rejected": False}]
        self.assertEqual(len(load_scenario(self.write(data)).requests), 1)

    def test_missing_column_named(self):
        data = self.base()
        data["request_observations"]["columns"].remove("is_canary")
        with self.assertRaisesRegex(FixtureError, "is_canary"):
            load_scenario(self.write(data))

    def test_timestamp_without_offset_rejected(self):
        data = self.base()
        data["window"]["start"] = "2026-12-03T02:00:00"
        with self.assertRaisesRegex(FixtureError, "no UTC offset"):
            load_scenario(self.write(data))

    def test_empty_file_and_bad_json(self):
        with self.assertRaisesRegex(FixtureError, "missing required field 'window'"):
            load_scenario(self.write({}))
        bad = self.write({})
        Path(bad).write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(FixtureError, "invalid JSON"):
            load_scenario(bad)


if __name__ == "__main__":
    unittest.main()
