"""Write the sample incidents X1-X3 to fixtures/custom, or one random new incident.

    python scripts/make_scenario.py              # X1-X3 into fixtures/custom
    python scripts/make_scenario.py --random 42  # one random incident (seed 42) to stdout path

The files use the organizers' compact format plus an "expected" answer key the agent never sees.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from adapters.telemetry.synthetic import SAMPLES, build, random_recipe  # noqa: E402

OUT = ROOT / "fixtures" / "custom"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--random", type=int, help="write one random incident with this seed")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.random is not None:
        data = build(random_recipe(f"G{args.random}", args.random))
        path = OUT / f"scenario-G{args.random}.json"
        path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        print(path)
        return
    index = []
    for recipe in SAMPLES:
        data = build(recipe)
        name = f"scenario-{recipe['id']}.json"
        (OUT / name).write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        index.append({"id": recipe["id"], "title": recipe["title"], "file": name, "source": "sample"})
        print(OUT / name)
    (OUT / "index.json").write_text(json.dumps({"scenarios": index}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
