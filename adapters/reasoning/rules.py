"""Reasoning adapter: deterministic rules. Used when the model is switched off or unavailable.

It answers in the same JSON shape as the model, built only from what the rules already found
(the classifier and the attribution), so the rest of the pipeline does not care which adapter
ran. It cannot judge intent from free text, so intent is "deliberate_mitigation" only when the
commit message matches the declared emergency pattern, and "unclear" otherwise.

Owner: Shihab.
"""

from __future__ import annotations

import json
import re
from typing import Any


class RulesReasoning:
    source = "rules"
    model = "deterministic rules"

    def analyze(self, packet: dict[str, Any], hints: dict[str, Any] | None = None) -> dict[str, Any]:
        h = hints or {}
        change = h.get("change") or {}
        pattern = h.get("emergency_pattern")
        message = change.get("message", "")
        emergency = bool(pattern and re.search(pattern, message))
        if not change:
            intent, why = "unclear", "no recorded change explains the failure"
        elif emergency:
            intent, why = "deliberate_mitigation", f"the commit message matches the emergency pattern {pattern!r}"
        else:
            intent, why = "unclear", "rules cannot judge intent from a commit message; a person should read it"
        answer = {
            "narrative": h.get("narrative") or "The rules found no single cause.",
            "log_reading": h.get("log_reading") or "No log reading from the rules.",
            "failure_mode": h.get("mode", "unknown"),
            "intent": intent,
            "intent_reason": why,
            "caller": h.get("caller") or "",
            "callee": h.get("callee") or "",
            "unknowns": ["whether the change was deliberate (rules do not read commit messages for meaning)"],
            "evidence": h.get("evidence", []),
        }
        return {"source": self.source, "model": self.model, "status": "ok", "raw": json.dumps(answer)}
