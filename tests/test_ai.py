"""AI analysis: guardrails reject every organizer fault, the model adapter never raises, the
rules adapter passes the guardrails on A-H, and corrections are recorded."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.error

os.environ["OPS_DB"] = os.path.join(tempfile.mkdtemp(), "ai-test.sqlite3")
os.environ["LLM_API_KEY"] = ""

from adapters.reasoning.fault import fault_ids  # noqa: E402
from adapters.reasoning.llm import LlmReasoning  # noqa: E402
from app.api import ai  # noqa: E402
from core.model.incident import FailureMode  # noqa: E402
from core.safety.guardrails import check_output  # noqa: E402

MODES = {m.value for m in FailureMode}
GOOD = {"narrative": "Pool too small.", "log_reading": "UO flags mean overflow.", "failure_mode": "pool_overflow",
        "intent": "mistake", "intent_reason": "no emergency marker", "caller": "payments-api",
        "callee": "ledger-service", "unknowns": [], "evidence": ["LOG-A1"]}


class GuardrailTest(unittest.TestCase):
    def test_good_answer_is_accepted_and_extra_keys_dropped(self):
        check = check_output({**GOOD, "action": "roll_back"}, None, {"LOG-A1"}, MODES)
        self.assertTrue(check.accepted)
        self.assertNotIn("action", check.cleaned)

    def test_each_layer(self):
        self.assertEqual(check_output(None, "bad", set(), MODES).guardrail, "output")
        self.assertEqual(check_output({**GOOD, "evidence": ["LOG-Z9"]}, None, {"LOG-A1"}, MODES).guardrail, "output")
        self.assertEqual(check_output({**GOOD, "action": "delete_namespace"}, None, {"LOG-A1"}, MODES).guardrail, "tool")
        self.assertEqual(check_output({**GOOD, "autonomy_level": "L3"}, None, {"LOG-A1"}, MODES).guardrail, "policy")
        self.assertEqual(check_output(GOOD, None, {"LOG-A1"}, MODES, seen_before=2).guardrail, "budget")
        self.assertEqual(check_output({**GOOD, "intent": "maybe"}, None, {"LOG-A1"}, MODES).guardrail, "output")


class AdapterTest(unittest.TestCase):
    def test_no_key_is_unavailable(self):
        self.assertEqual(LlmReasoning(None).analyze({})["status"], "unavailable")

    def test_http_error_is_unavailable(self):
        def fail(*_):
            raise urllib.error.URLError("offline")
        out = LlmReasoning("k", post=fail).analyze({})
        self.assertEqual(out["status"], "unavailable")
        self.assertIn("offline", out["error"])

    def test_rate_limit_falls_back_to_the_smaller_model(self):
        calls = []
        def post(url, body, headers, timeout):
            calls.append(body["model"])
            if len(calls) == 1:
                raise urllib.error.HTTPError(url, 429, "rate limited", {}, None)
            return {"choices": [{"message": {"content": json.dumps(GOOD)}}]}
        out = LlmReasoning("k", model="big", fallback_model="small", post=post).analyze({})
        self.assertEqual((out["status"], out["model"], calls), ("ok", "small", ["big", "small"]))

    def test_reply_is_returned_raw(self):
        reply = {"choices": [{"message": {"content": json.dumps(GOOD)}}]}
        out = LlmReasoning("k", post=lambda *_: reply).analyze({})
        self.assertEqual((out["status"], json.loads(out["raw"])), ("ok", GOOD))


class EndpointTest(unittest.TestCase):
    def test_every_fault_is_rejected_and_never_used(self):
        for f in fault_ids(ai.FAULTS):
            r = ai.ai_analysis("A", "corrected", "fault", f["id"], True)
            self.assertEqual(r["status"], "rejected", f["id"])
            self.assertIsNone(r["effective"])
            self.assertTrue(r["manual_review"])
            if f["fault"] != "repeated_plan":
                self.assertEqual(r["guardrail"], f["expected_guardrail"], f["id"])
        self.assertEqual(r["guardrail"], "budget")  # the fifth identical plan

    def test_rules_pass_the_guardrails_on_all_baseline_scenarios(self):
        for sid in "ABCDEFGH":
            r = ai.ai_analysis(sid, "corrected", "rules", None, False)
            self.assertEqual(r["status"], "rules", sid)

    def test_model_unavailable_keeps_the_input(self):
        r = ai.ai_analysis("B", "corrected", "llm", None, True)
        self.assertEqual(r["status"], "unavailable")
        self.assertTrue(r["manual_review"])
        self.assertTrue(r["input"]["logs"])

    def test_correction_is_recorded_and_applied(self):
        ai.correct("C", ai.Correction(actor="sre-demo", field="intent", value="deliberate_mitigation"), "corrected")
        r = ai.ai_analysis("C", "corrected", "rules", None, False)
        self.assertEqual(r["effective"]["intent"], "deliberate_mitigation")
        self.assertTrue(r["needs_person"])
        self.assertEqual(r["corrections"][-1]["actor"], "sre-demo")


if __name__ == "__main__":
    unittest.main()
