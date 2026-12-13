"""Rescore saved spans with a post-processing step, without rerunning retrieval.

    python bench/rescore.py --split dev --source selfgraph_d2 --focus 600 --top 10 --name d2_f600

Every step here is applied to baselines and to ClauseGraph alike, so a gain from it is not credited
to the graph. --focus W narrows each of the first --top spans to its
best W-character window (clausegraph/focus.py), then keeps every original span after them.
"""

from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from clausegraph.focus import focus  # noqa: E402
from score import load_ranked, load_split, score, table  # noqa: E402


@lru_cache(maxsize=256)
def read(source_id: str) -> str:
    return (ROOT / "data/corpus" / source_id).read_text()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--source", required=True, help="results/raw/<split>/<source>.json")
    ap.add_argument("--name", required=True)
    ap.add_argument("--focus", type=int, default=0)
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()
    rows, gts = load_split(args.split)
    ranked, lat = load_ranked(ROOT / f"results/raw/{args.split}/{args.source}.json")
    if args.focus:
        ranked = [focus(t["query"], r, read, width=args.focus, top=args.top) for t, r in zip(rows, ranked)]
    out = score(gts, ranked, lat, {"config": vars(args), "cost_usd_per_query": 0.0})
    dest = ROOT / f"results/{args.split}/{args.name}.json"
    dest.write_text(json.dumps(out, indent=1))
    print(table(out, args.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
