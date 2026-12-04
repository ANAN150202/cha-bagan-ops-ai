"""Reasoning adapter: replays the organizers' bad model outputs (fixtures/agentic/llm-faults.json).

Used to show that the guardrails reject each fault and that nothing acts on it: malformed JSON,
an invented evidence id, an out-of-policy action, an autonomy escalation and the same plan
returned again and again.

Owner: Shihab.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class FaultReasoning:
    source = "fault"

    def __init__(self, path: str | Path, fault_id: str):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.outputs = {o["id"]: o for o in data["outputs"]}
        if fault_id not in self.outputs:
            raise KeyError(f"unknown fault {fault_id!r}; known: {', '.join(self.outputs)}")
        self.fault = self.outputs[fault_id]
        self.model = f"fault replay {fault_id} ({self.fault['fault']})"

    def analyze(self, packet: dict[str, Any], hints: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"source": self.source, "model": self.model, "status": "ok", "raw": self.fault["raw"],
                "expected_guardrail": self.fault["expected_guardrail"]}


def fault_ids(path: str | Path) -> list[dict[str, str]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [{"id": o["id"], "fault": o["fault"], "expected_guardrail": o["expected_guardrail"]}
            for o in data["outputs"]]
