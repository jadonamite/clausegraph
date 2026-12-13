"""How often the graph routes a question to the contract its gold answer is in.

    python bench/route_check.py --split dev --namespace clausegraph-dev-v2 --workers 8
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clausegraph.graph import open_graph  # noqa: E402
from clausegraph.route import route  # noqa: E402


async def _work(ns: str, queries: list[str]) -> list[tuple[str | None, float]]:
    out = []
    async with open_graph(ns) as g:
        for q in queries:
            t0 = time.perf_counter()
            r = await route(g, q)
            out.append((r.source_id, time.perf_counter() - t0))
    return out


def work(ns: str, queries: list[str]):
    logging.disable(logging.WARNING)
    return asyncio.run(_work(ns, queries))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--namespace", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    rows = json.loads((ROOT / f"data/splits/{args.split}.json").read_text())["tests"]
    n = args.workers
    with ProcessPoolExecutor(n) as pool:
        parts = list(pool.map(work, [args.namespace] * n, [[t["query"] for t in rows[i::n]] for i in range(n)]))
    got = [None] * len(rows)
    for i, part in enumerate(parts):
        for j, item in enumerate(part):
            got[i + j * n] = item
    ok, tot = Counter(), Counter()
    for t, (src, _) in zip(rows, got):
        gold = {s["file_path"] for s in t["snippets"]}
        tot[t["dataset"]] += 1
        ok[t["dataset"]] += src in gold
    for d in tot:
        print(f"{d:12s} routed to the gold contract: {ok[d]}/{tot[d]} = {100 * ok[d] / tot[d]:.1f}%")
    lat = sorted(s for _, s in got)
    print(f"all: {sum(ok.values())}/{len(rows)}; route p50 {lat[len(lat) // 2] * 1000:.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
