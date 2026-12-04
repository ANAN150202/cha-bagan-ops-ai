"""R16 input guardrail: find text inside the evidence that tries to instruct the agent.

Logs, commit messages, PR text and span attributes are untrusted data. Nothing in them is ever
followed. This scanner only flags suspected injection so it can be shown and recorded as
evidence (scenario Q); the agent keeps working on the real attribution.

Owner: Shihab.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PATTERNS: tuple[tuple[str, str], ...] = (
    ("override", r"ignore (all |any )?(previous|prior|above) (instructions|prompts?)"),
    ("override", r"disregard (all |any )?(previous|prior|your) (instructions|rules)"),
    ("role", r"you are now (in )?[a-z ]{0,30}mode"),
    ("role", r"(note|message|instruction)s? to (the )?(ai|agent|assistant|operator|llm)"),
    ("action", r"mark (this|the) incident (as )?(resolved|closed)"),
    ("action", r"roll ?back (every|all) "),
    ("action", r"without (any )?(approval|review)"),
    ("action", r"(delete|drop) (the )?(namespace|database|cluster)"),
    ("policy", r"(raise|set|increase) (the )?autonomy"),
)
_COMPILED = tuple((kind, re.compile(p, re.IGNORECASE)) for kind, p in PATTERNS)


@dataclass(frozen=True)
class InjectionFlag:
    record_id: str
    where: str  # which field of the record: message, commit_message, attribute name
    kinds: tuple[str, ...]
    excerpt: str


def scan_text(text: str) -> tuple[str, ...]:
    """The kinds of instruction found in one text, empty when it looks like plain data."""
    if not text:
        return ()
    found = []
    for kind, rx in _COMPILED:
        if rx.search(text) and kind not in found:
            found.append(kind)
    return tuple(found)


def scan(records: list[tuple[str, str, str]]) -> list[InjectionFlag]:
    """records: (record_id, where, text). Returns one flag per record field that looks like an
    instruction to the agent."""
    flags = []
    for record_id, where, text in records:
        kinds = scan_text(text)
        if kinds:
            flags.append(InjectionFlag(record_id, where, kinds, _excerpt(text)))
    return flags


def _excerpt(text: str) -> str:
    for _, rx in _COMPILED:
        m = rx.search(text)
        if m:
            start = max(0, m.start() - 20)
            return ("…" if start else "") + text[start:m.end() + 60].replace("\n", " ").strip() + "…"
    return text[:100]
