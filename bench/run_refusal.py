"""How often ClauseGraph refuses: questions no contract answers (should refuse) and real benchmark
questions (should not). Each question goes through the app's own plan (NIM) and gate (check_answerable
on the library catalog, plus the named contract); no retrieval, no answer.

    python bench/run_refusal.py --split test --sample 100
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clausegraph import library, qa  # noqa: E402

NAMESPACES = {"test": library.NAMESPACE, "dev": "clausegraph-dev-app"}


def sample(split: str, n: int, seed: int = 7) -> list[dict]:
    """n real questions, an equal share from each dataset, fixed seed."""
    rows = json.loads((ROOT / f"data/splits/{split}.json").read_text())["tests"]
    by = defaultdict(list)
    for t in rows:
        by[t["dataset"]].append(t)
    rnd = random.Random(seed)
    per = n // len(by)
    return [t for d in sorted(by) for t in rnd.sample(by[d], min(per, len(by[d])))]


async def run(split: str, n: int) -> dict:
    neg = json.loads((ROOT / "bench/refusal_questions.json").read_text())
    items = [(kind, q) for kind in ("unknown_contract", "unknown_topic", "off_topic") for q in neg[kind]]
    items += [(f"real:{t['dataset']}", t["query"]) for t in sample(split, n)]
    rows = []
    async with library.open_library(NAMESPACES[split], embeddings=False) as g, \
            library.open_library(NAMESPACES[split] + "-catalog", embeddings=False) as cat:
        for i, (kind, q) in enumerate(items, 1):
            t0 = time.perf_counter()
            p = await qa.plan(q)
            reason, rep = await qa.screen(q, p, g, cat, p.as_of)
            rows.append({"kind": kind, "question": q, "refused": reason is not None, "reason": reason,
                         "verdict": rep["verdict"], "plan": p.__dict__, "seconds": round(time.perf_counter() - t0, 2)})
            if i % 20 == 0:
                print(f"  {i}/{len(items)}", flush=True)
    groups = defaultdict(list)
    for r in rows:
        groups[r["kind"]].append(r["refused"])
        groups["should_refuse" if not r["kind"].startswith("real:") else "real (should answer)"].append(r["refused"])
    summary = {k: {"questions": len(v), "refused": sum(v), "rate": round(100 * sum(v) / len(v), 1)}
               for k, v in sorted(groups.items())}
    # A plan without a model fell back to the heuristic (NIM failed or rate limited): such a run is not
    # a measurement of the app, so the count is reported beside the rates.
    fallback = sum(r["plan"]["model"] is None for r in rows)
    out = {"split": split, "summary": summary, "plan_fallbacks": fallback, "rows": rows}
    dest = ROOT / f"results/{split}/refusal.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1, default=str))
    for k, v in summary.items():
        print(f"{k:28s} {v['refused']:3d}/{v['questions']:3d} refused  ({v['rate']}%)")
    print(f"plans that fell back to the heuristic: {fallback}/{len(rows)}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--sample", type=int, default=100)
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    asyncio.run(run(args.split, args.sample))
    return 0


if __name__ == "__main__":
    sys.exit(main())
