"""Paired bootstrap of recall between two saved runs, at equal characters returned.

    python bench/compare.py --split dev selfgraph_v2_route_d0 twostage_bm25

Datasets weighted equally, as in the official score. Resamples questions 2,000 times (seed 0).
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))

from legalbenchrag.benchmark_types import RetrievedSnippet  # noqa: E402
from legalbenchrag.run_benchmark import QAResult  # noqa: E402
from score import disjoint, load_ranked, load_split, within_budget  # noqa: E402


def per_question_recall(gts, ranked, budget: int) -> list[float]:
    out = []
    for gt, r in zip(gts, ranked):
        snips = [RetrievedSnippet(file_path=f, span=(s, e), score=1.0) for f, s, e in within_budget(disjoint(r), budget)]
        out.append(QAResult(qa_gt=gt, retrieved_snippets=snips).recall)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--budgets", default="2000,8000")
    args = ap.parse_args()
    _, gts = load_split(args.split)
    a, _ = load_ranked(ROOT / f"results/raw/{args.split}/{args.a}.json")
    b, _ = load_ranked(ROOT / f"results/raw/{args.split}/{args.b}.json")
    ds = [g.tags[0] for g in gts]
    n = len(gts)
    for budget in map(int, args.budgets.split(",")):
        diffs = [x - y for x, y in zip(per_question_recall(gts, a, budget), per_question_recall(gts, b, budget))]

        def mean(idx) -> float:
            by: dict[str, list[float]] = {}
            for i in idx:
                by.setdefault(ds[i], []).append(diffs[i])
            return sum(sum(v) / len(v) for v in by.values()) / len(by)

        rng = random.Random(0)
        boots = sorted(mean([rng.randrange(n) for _ in range(n)]) for _ in range(2000))
        print(f"{budget} chars: {args.a} - {args.b} recall = {100 * mean(range(n)):+.1f} pts, "
              f"95% CI [{100 * boots[50]:+.1f}, {100 * boots[1949]:+.1f}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
