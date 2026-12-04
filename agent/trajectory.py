"""R15: one recorded agent step. Every step goes to the audit log, so an incident's whole
trajectory can be replayed step by step: input digest, reasoning summary, tool, arguments,
result, guardrail decision, duration and tokens.

Owner: Shihab.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Step:
    n: int
    kind: str  # tool, rejected, question, answer, stopped, finished
    input_digest: str  # hash of what the planner saw, so a replay can show it was the same input
    thought: str  # the planner's short reasoning summary
    tool: str | None
    args: dict[str, Any]
    result: Any
    guardrail: dict[str, Any]  # {"decision": "accepted"|"rejected", "layer": ..., "problems": [...]}
    duration_ms: int
    tokens: int
    planner: str  # llm model id, "rules" or "fault replay"
    note: str = ""
    flags: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        if self.kind == "rejected":
            return f"step {self.n}: rejected by the {self.guardrail.get('layer')} guardrail"
        if self.kind == "stopped":
            return f"step {self.n}: agent stopped: {self.note}"
        if self.tool:
            return f"step {self.n}: {self.tool}"
        return f"step {self.n}: {self.kind}"
