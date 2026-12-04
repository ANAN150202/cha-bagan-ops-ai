"""Print the R1 indicator for every scenario: raw vs user-visible error rate, what each
exclusion removed, burn rate, firing tiers and budget consumed.

Run from the repo root:
    python scripts/r1_report.py                     # corrected reading (default)
    python scripts/r1_report.py --reading part1
    python scripts/r1_report.py --objective 0.99    # same data, different objective
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.telemetry.fixture_loader import load_index, load_scenario  # noqa: E402
from app.settings import load_config  # noqa: E402
from core.analysis.api import burn_ladder, compute_sli, compute_sli_from_metrics  # noqa: E402
from core.model.config import Objective  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reading", choices=["corrected", "part1"], default="corrected")
    parser.add_argument("--objective", type=float, help="override the objective, e.g. 0.99")
    args = parser.parse_args()

    cfg = load_config()
    if args.objective:
        cfg = replace(cfg, default_objective=Objective(args.objective, cfg.default_objective.window_days))
    folder = ROOT / cfg.fixtures_dir / ("corrected" if args.reading == "corrected" else "")
    edge = cfg.edge_service
    obj = cfg.default_objective.objective

    print(f"R1 indicator at {edge} | reading: {args.reading} | objective: {obj:.3%} | "
          f"long windows: '{cfg.burn_assumption}' assumption\n")
    print(f"{'':2} {'raw err':>8} {'canary':>7} {'ratelim':>7} {'retry':>6} {'user err':>9} "
          f"{'burn':>7} {'tiers':>9} {'budget':>7}  metrics agree")
    notes: list[str] = []
    for entry in load_index(folder):
        s = load_scenario(folder / entry["file"])
        r = compute_sli(s.requests, edge, s.window, cfg)
        m = compute_sli_from_metrics(s.metrics, edge, s.window, cfg)
        b = burn_ladder(s.requests, edge, s.window, cfg)
        removed = {e.rule: e.removed for e in r.exclusions}
        tiers = ",".join(map(str, b.firing_tiers)) or "none"
        if s.id == "A":
            notes = [f"Scenario A: {n}" for n in b.assumptions]
        agree = "yes" if (m.total, m.good) == (r.total, r.good) else f"NO ({m.total - m.good}/{m.total})"
        print(f"{s.id:2} {r.raw_error_rate:8.2%} {removed.get('canary-route', 0):7,} "
              f"{removed.get('mesh-local-rate-limit', 0):7,} {removed.get('retried-attempt', 0):6,} "
              f"{1 - r.sli:9.2%} {b.single_window_burn:6.1f}x {tiers:>9} {b.budget_consumed:7.2%}  {agree}")
    print("\nPAGE when any tier fires (long AND short window above its threshold).")
    print("\n".join(notes))


if __name__ == "__main__":
    main()
