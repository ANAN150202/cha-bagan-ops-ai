"""Print the R2 attribution for each scenario: failure mode, the change that caused it,
the evidence it rests on, and what was ruled out.

Run from the repo root:
    python scripts/r2_report.py                   # every scenario, corrected reading
    python scripts/r2_report.py --scenario A      # one scenario with full evidence
    python scripts/r2_report.py --reading part1
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.telemetry.fixture_loader import load_index, load_scenario  # noqa: E402
from adapters.telemetry.safety_inputs import decision_time  # noqa: E402
from app.settings import load_config  # noqa: E402
from core.analysis.api import rank_candidates  # noqa: E402


def wrap(text: str, indent: str) -> str:
    return textwrap.fill(text, width=110, initial_indent=indent, subsequent_indent=indent + "  ")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reading", choices=["corrected", "part1"], default="corrected")
    parser.add_argument("--scenario", help="one scenario id, e.g. A")
    args = parser.parse_args()

    cfg = load_config()
    folder = ROOT / cfg.fixtures_dir / ("corrected" if args.reading == "corrected" else "")
    entries = {str(e["id"]): e for e in load_index(folder)}
    if args.scenario and args.scenario not in entries:
        sys.exit(f"Unknown scenario {args.scenario!r}. Known: {', '.join(entries)}")
    wanted = [args.scenario] if args.scenario else list(entries)

    print(f"R2 attribution | reading: {args.reading}\n")
    for sid in wanted:
        s = load_scenario(folder / entries[sid]["file"])
        a = rank_candidates(s.metrics, s.logs, s.spans, s.revisions, cfg, decision_time(s), args.reading)[0]
        print(f"== {s.id}: {s.title}  [{a.failure_mode.value}]")
        if a.declined:
            print(f"   NOT ATTRIBUTED, review requested. Missing: {', '.join(a.missing_evidence)}")
        else:
            print(f"   CAUSE  {a.object_kind}/{a.object_name}")
            print(f"          {a.field}: {a.previous_value} -> {a.current_value}  (commit {a.change_event})")
        print(wrap(a.narrative, "   "))
        refs = ", ".join(f"{e.kind}:{e.ref_id}" for e in a.evidence)
        print(wrap(f"evidence: {refs}", "   "))
        if args.scenario:
            for e in a.evidence:
                print(wrap(f"{e.kind:8} {e.ref_id:8} {e.note}", "     "))
        for r in a.ruled_out:
            print(wrap(f"x {r}", "   "))
        print()


if __name__ == "__main__":
    main()
