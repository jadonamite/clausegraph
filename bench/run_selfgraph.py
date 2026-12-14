"""Score ClauseGraph (SelfGraph on HydraDB) on a split with the official scorer.

    python bench/run_selfgraph.py --split dev --name d2 --depth 2

Assumes `python -m clausegraph.ingest --split <split>` has loaded the namespace. No LLM and no
embedding calls happen at the levels used here, so the cost per question is zero API spend.
Latency is timed per question, end to end, including the evidence reads. Worker processes run in
parallel for throughput, so latency is measured under that load; --workers 1 gives the unloaded figure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from concurrent.futures import ProcessPoolExecutor
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from clausegraph.graph import open_graph  # noqa: E402
from clausegraph.route import clauses  # noqa: E402
from clausegraph.search import dedupe, search  # noqa: E402


def _read(source_id: str, _cache: dict = {}) -> str:  # noqa: B006
    if source_id not in _cache:
        _cache[source_id] = (ROOT / "data/corpus" / source_id).read_text()
    return _cache[source_id]
from score import load_split, save_ranked, score, table  # noqa: E402


SEARCH_KEYS = ("mode", "sections", "xref", "defs", "follow", "per", "width", "depth", "strategy", "rerank", "k", "max_nodes", "budget", "relations", "no_passages", "level", "namespace", "split")


async def _worker_async(opts: dict, queries: list[str]) -> list[tuple[list, float]]:
    rel_types = tuple(opts["relations"].split(",")) if opts["relations"] else None
    out = []
    async with open_graph(opts["namespace"] or f"clausegraph-{opts['split']}", level=opts["level"]) as g:
        for q in queries:
            if opts["mode"] == "route":
                hits, r, secs = await clauses(g, q, _read, width=opts["width"], depth=opts["depth"],
                                              sections=opts["sections"], walk=opts["depth"] > 0,
                                              xref=opts["xref"], defs=opts["defs"], follow=opts["follow"], per=opts["per"])
                out.append(([(h.source_id, h.start, h.end) for h in hits], secs, r.walk_failed))
                continue
            res = await search(g, q, depth=opts["depth"], strategy=opts["strategy"], rerank=opts["rerank"],
                               k=opts["k"], max_nodes=opts["max_nodes"], budget_tokens=opts["budget"],
                               passages=not opts["no_passages"], relation_types=rel_types)
            out.append(([(h.source_id, h.start, h.end) for h in dedupe(res.hits)], res.seconds, False))
    return out


def _worker(opts: dict, queries: list[str]) -> list[tuple[list, float]]:
    logging.disable(logging.WARNING)
    return asyncio.run(_worker_async(opts, queries))


def run(args) -> dict:
    rows, gts = load_split(args.split)
    if args.limit:
        rows, gts = rows[: args.limit], gts[: args.limit]
    opts = {k: getattr(args, k) for k in SEARCH_KEYS}
    n = max(1, args.workers)
    # Each worker process owns one graph connection and a contiguous slice of questions; one question
    # at a time per process, so each latency is that question's own end-to-end time.
    slices = [rows[i::n] for i in range(n)]
    with ProcessPoolExecutor(max_workers=n) as pool:
        parts = list(pool.map(_worker, [opts] * n, [[t["query"] for t in sl] for sl in slices]))
    by_pos: dict[int, tuple[list, float]] = {}
    for i, part in enumerate(parts):
        for j, item in enumerate(part):
            by_pos[i + j * n] = item
    ranked = [by_pos[i][0] for i in range(len(rows))]
    latencies = [by_pos[i][1] for i in range(len(rows))]
    walk_failed = sum(by_pos[i][2] for i in range(len(rows)))
    save_ranked(ROOT / f"results/raw/{args.split}/selfgraph_{args.name}.json", rows, ranked, latencies)
    config = {k: v for k, v in vars(args).items() if k not in ("split", "limit")}
    return score(gts, ranked, latencies, {"config": config, "cost_usd_per_query": 0.0, "workers": n, "walk_timeouts": walk_failed,
                                          "mean_spans": sum(map(len, ranked)) / max(1, len(ranked))})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--namespace", default=None)
    ap.add_argument("--level", default="balanced", choices=["light", "balanced"])
    ap.add_argument("--mode", default="walk", choices=["walk", "route"],
                    help="walk: SelfGraph retrieve only; route: route to the contract through the graph first")
    ap.add_argument("--sections", type=int, default=12)
    ap.add_argument("--xref", action="store_true", help="route mode: follow REFERS_TO from the top sections")
    ap.add_argument("--defs", action="store_true", help="route mode: follow USES to definitions (v3 graph)")
    ap.add_argument("--follow", type=int, default=3, help="how many top sections have their links followed")
    ap.add_argument("--per", type=int, default=2, help="linked windows kept per section and link type")
    ap.add_argument("--width", type=int, default=600)
    ap.add_argument("--depth", type=int, default=2, help="walk depth; 0 with --mode route skips the walk")
    ap.add_argument("--strategy", default=None, choices=[None, "bfs", "dfs", "ppr"])
    ap.add_argument("--rerank", default=None, choices=[None, "off", "lexical"])
    ap.add_argument("--k", type=int, default=20)
    ap.add_argument("--max-nodes", type=int, default=200)
    ap.add_argument("--budget", type=int, default=6000)
    ap.add_argument("--relations", default=None, help="comma list of relation types to keep")
    ap.add_argument("--no-passages", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=6, help="worker processes; each runs one question at a time")
    args = ap.parse_args()
    out = run(args)
    dest = ROOT / f"results/{args.split}/selfgraph_{args.name}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(table(out, f"selfgraph {args.name}"))
    print(table(out, f"selfgraph {args.name} (by k)", by="by_k"))
    print(f"mean spans per query {out['mean_spans']:.1f} -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
