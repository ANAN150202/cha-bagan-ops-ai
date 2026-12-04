"""Print the R3 blast radius and severity for each scenario: affected services and routes,
internal vs user-visible error rate, retry amplification with its counters, and severity.

Run from the repo root:
    python scripts/r3_report.py                   # every scenario, corrected reading
    python scripts/r3_report.py --scenario D      # one scenario with every route and counter
    python scripts/r3_report.py --reading part1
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
from core.analysis.api import blast_radius, burn_ladder, rank_candidates, severity  # noqa: E402


def wrap(text: str, indent: str) -> str:
    return textwrap.fill(text, width=110, initial_indent=indent, subsequent_indent=indent + "  ")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reading", choices=["corrected", "part1"], default="corrected")
    parser.add_argument("--scenario", help="one scenario id, e.g. E")
    args = parser.parse_args()

    cfg = load_config()
    folder = ROOT / cfg.fixtures_dir / ("corrected" if args.reading == "corrected" else "")
    entries = {str(e["id"]): e for e in load_index(folder)}
    if args.scenario and args.scenario not in entries:
        sys.exit(f"Unknown scenario {args.scenario!r}. Known: {', '.join(entries)}")
    wanted = [args.scenario] if args.scenario else list(entries)

    print(f"R3 blast radius and severity | reading: {args.reading}\n")
    for sid in wanted:
        s = load_scenario(folder / entries[sid]["file"])
        r = blast_radius(s.requests, s.metrics, s.logs, s.spans, s.context, s.window, cfg, args.reading)
        burn = burn_ladder(s.requests, cfg.edge_service, s.window, cfg)
        cause = rank_candidates(s.metrics, s.logs, s.spans, s.revisions, cfg, decision_time(s), args.reading)[0]
        sev, why = severity(burn, r, cause)
        print(f"== {s.id}: {s.title}  [{sev.value}]  scope: {r.scope}")
        print(wrap(why, "   "))
        print(f"   services: {', '.join(r.services) or 'none'}")
        print(f"   user-visible {r.user_visible_error_rate:.2%} of {r.user_visible_requests:,} | "
              f"internal {r.internal_error_rate:.2%} | amplification "
              f"{'-' if r.retry_amplification is None else f'{r.retry_amplification:.2f}x'}"
              f"{'' if r.load_amplification is None else f' | load {r.load_amplification:.2f}x'}")
        print(wrap(f"internal = {r.internal_basis}", "   "))
        if args.scenario:
            for svc in r.services:
                print(wrap(f"+ {svc}: {r.roles.get(svc, '')}", "   "))
            for x in r.not_affected:
                print(wrap(f"- {x}", "   "))
            for ri in r.route_impact:
                print(f"     {ri.route:24} {ri.requests:>7,} req  {ri.errors:>6,} err  "
                      f"{ri.error_rate:7.2%}  (raw failed {ri.raw_errors:,})")
            print(wrap(f"counters: {r.counters} from {', '.join(r.counter_refs) or 'request rows'}", "   "))
        for n in r.notes:
            print(wrap(f"* {n}", "   "))
        print()


if __name__ == "__main__":
    main()
