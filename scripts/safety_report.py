"""Print the recovery plan and the safety-chain verdict for each scenario (R4/R5).

Run from the repo root:
    python scripts/safety_report.py                       # every scenario at the configured autonomy
    python scripts/safety_report.py --scenario F --detail # every guard's reason for F
    python scripts/safety_report.py --autonomy 3          # same data, different autonomy level
    python scripts/safety_report.py --scenario F --approved-by sre-demo

The target change comes from R2 attribution. A declined attribution gets a plan that
only escalates.
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.telemetry.fixture_loader import load_index, load_scenario  # noqa: E402
from adapters.telemetry.safety_inputs import decision_time, revision_for, safety_context  # noqa: E402
from app.settings import load_config  # noqa: E402
from core.analysis.api import rank_candidates  # noqa: E402
from core.safety.api import blocking_reason, plan_ladder, safety_chain  # noqa: E402

MARK = {"allow": "ALLOW", "needs_approval": "HOLD ", "refuse": "REFUSE"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reading", choices=["corrected", "part1"], default="corrected")
    parser.add_argument("--scenario", help="one scenario id, e.g. F (default: A, F, G, H)")
    parser.add_argument("--autonomy", type=int, choices=[0, 1, 2, 3], help="override the autonomy level")
    parser.add_argument("--approved-by", help="record a named human approval for every action")
    parser.add_argument("--detail", action="store_true", help="print every guard's reason")
    args = parser.parse_args()

    cfg = load_config()
    folder = ROOT / cfg.fixtures_dir / ("corrected" if args.reading == "corrected" else "")
    wanted = [args.scenario] if args.scenario else None
    entries = {str(e["id"]): e for e in load_index(folder)}
    wanted = wanted or list(entries)
    unknown = [w for w in wanted if w not in entries]
    if unknown:
        sys.exit(f"Unknown scenario {unknown[0]!r}. Known: {', '.join(entries)}")

    level = cfg.safety.default_autonomy if args.autonomy is None else args.autonomy
    print(f"Safety chain | reading: {args.reading} | autonomy: L{level} | "
          f"approval: {args.approved_by or 'none'}\n")
    for sid in wanted:
        s = load_scenario(folder / entries[sid]["file"])
        attribution = rank_candidates(s.metrics, s.logs, s.spans, s.revisions, cfg,
                                      decision_time(s), args.reading)[0]
        rev = revision_for(s, attribution)
        plan = plan_ladder(f"INC-{s.id}", attribution, None, cfg)
        ctx = safety_context(s, rev, cfg, level, args.approved_by)
        print(f"== {s.id}: {s.title}")
        if attribution.declined:
            print(f"   cause: not attributed ({attribution.failure_mode.value}); "
                  f"missing {', '.join(attribution.missing_evidence)}")
        else:
            print(f"   cause (R2): {attribution.object_kind}/{attribution.object_name} {attribution.field} "
                  f"{attribution.previous_value} -> {attribution.current_value}, commit "
                  f"{attribution.change_event} by {rev.author if rev else 'unknown'}")
        for c in plan.considered:
            print(f"   - {c}")
        for action in plan.actions:
            v = safety_chain(action, ctx, cfg)
            print(f"   [{MARK[v.decision.value]}] L{action.ladder_level.value} {action.ladder_level.name.lower()}: "
                  f"{action.action} {action.target} ({action.idempotency_class.value}, "
                  f"{'reversible' if action.reversible else 'not reversible'}, scope {action.blast_scope})")
            reason = blocking_reason(v)
            if reason:
                print(textwrap.fill(reason, width=110, initial_indent="          why: ",
                                    subsequent_indent="               "))
            if args.detail:
                for r in v.results:
                    print(textwrap.fill(f"{r.guard}: {r.reason}", width=110,
                                        initial_indent=f"          {MARK[r.decision.value]} ",
                                        subsequent_indent="                 "))
        print()


if __name__ == "__main__":
    main()
