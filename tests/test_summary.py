"""Plain-language summary: every scenario gets all four parts, and each says the right thing."""

import os
import unittest

os.environ["OPS_DB"] = ":memory:"
os.environ["REASONING_ADAPTER"] = "rules"  # deterministic AI step, no network in tests
os.environ["LLM_API_KEY"] = ""

from app.api import main  # noqa: E402,F401
from app.api.summary import summary  # noqa: E402


class SummaryTest(unittest.TestCase):
    def test_every_scenario_has_all_parts(self):
        for reading in ("corrected", "part1"):
            for sid in "ABCDEFGH":
                s = summary(sid, reading)
                with self.subTest(reading=reading, scenario=sid):
                    for key in ("happening", "why", "recommend", "todo"):
                        self.assertTrue(s[key].strip(), key)

    def test_each_scenario_says_the_right_thing(self):
        expect = {
            "A": ("approval", "farhana"),
            "C": ("429", "not failing"),
            "E": ("payments-api-7d9f8c6b5-x4k2p", "not guessing"),
            "G": ("Argo CD", "Git"),
            "H": ("already tried", "loop"),
        }
        for sid, words in expect.items():
            s = summary(sid, "corrected")
            text = " ".join(s[k] for k in ("happening", "why", "recommend", "todo"))
            with self.subTest(scenario=sid):
                for w in words:
                    self.assertIn(w, text)

    def test_quiet_scenarios_say_nobody_is_paged(self):
        for sid in "BE":
            self.assertIn("nobody is paged", summary(sid, "corrected")["happening"])


if __name__ == "__main__":
    unittest.main()
