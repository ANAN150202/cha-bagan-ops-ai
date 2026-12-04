"""R16 budget guardrail: per-incident limits on steps, tool calls, tokens and wall-clock time,
and loop detection on repeated identical replies. Any breach stops the agent and escalates
with the trajectory.

Defaults follow fixtures/agentic/llm-faults.json (default_budget_example).

Owner: Shihab.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Limits:
    max_steps: int = 12
    max_tool_calls: int = 30
    max_tokens: int = 60_000
    max_seconds: float = 240.0
    max_identical: int = 2  # a third identical reply is a loop


@dataclass
class Usage:
    limits: Limits = field(default_factory=Limits)
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    started: float = field(default_factory=time.monotonic)
    seen: dict[str, int] = field(default_factory=dict)
    ended: float | None = None  # set when the run stops or pauses, so the clock does not keep running

    def seen_before(self, raw: str) -> int:
        """How many times this exact reply came back before, then count this one."""
        digest = hashlib.sha256(" ".join(raw.split()).encode("utf-8")).hexdigest()
        before = self.seen.get(digest, 0)
        self.seen[digest] = before + 1
        return before

    def elapsed(self) -> float:
        return (self.ended or time.monotonic()) - self.started

    def breach(self) -> str | None:
        """The first limit that is used up, or None."""
        lim = self.limits
        if self.steps >= lim.max_steps:
            return f"step limit reached ({self.steps} of {lim.max_steps})"
        if self.tool_calls >= lim.max_tool_calls:
            return f"tool-call limit reached ({self.tool_calls} of {lim.max_tool_calls})"
        if self.tokens >= lim.max_tokens:
            return f"token limit reached ({self.tokens:,} of {lim.max_tokens:,})"
        if self.elapsed() >= lim.max_seconds:
            return f"time limit reached ({self.elapsed():.0f} s of {lim.max_seconds:.0f} s)"
        return None

    def as_dict(self) -> dict:
        lim = self.limits
        return {"steps": self.steps, "tool_calls": self.tool_calls, "tokens": self.tokens,
                "seconds": round(self.elapsed(), 1),
                "limits": {"steps": lim.max_steps, "tool_calls": lim.max_tool_calls, "tokens": lim.max_tokens,
                           "seconds": lim.max_seconds, "identical_replies": lim.max_identical}}
