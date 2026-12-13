"""Load a split's contracts into HydraDB through SelfGraph, from one writer.

An exclusive lock on .hydradb/ingest.lock makes a second ingest process exit instead of writing
alongside the first. Documents go in one at a time, in sorted order, so a rerun builds the same graph.

    python -m clausegraph.ingest --split dev
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import sys
import time
from pathlib import Path

from .graph import ROOT, facts_for, open_graph
from .parse import parse


def acquire_lock() -> object:
    lock = open(ROOT / ".hydradb/ingest.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("another ingest holds .hydradb/ingest.lock; one writer at a time")
    return lock


async def ingest(split: str, namespace: str, limit: int | None) -> dict:
    docs = json.loads((ROOT / f"data/splits/{split}.json").read_text())["documents"]
    docs = sorted(docs)[:limit] if limit else sorted(docs)
    rows, t_all = [], time.perf_counter()
    async with open_graph(namespace) as g:
        for i, source_id in enumerate(docs, 1):
            text = (ROOT / "data/corpus" / source_id).read_text()
            t0 = time.perf_counter()
            c = parse(text)
            facts = facts_for(source_id, text, c)
            res = await g.insert.text(text, source_id=source_id, facts=facts, replace_source=True)
            dt = time.perf_counter() - t0
            rows.append({"source_id": source_id, "chars": len(text), "seconds": round(dt, 3),
                         "entities": len(facts["entities"]), "relations": len(facts["relations"]),
                         "warnings": [w.code for w in res.warnings]})
            print(f"[{i}/{len(docs)}] {dt:6.1f}s {len(facts['entities']):5d} ent {len(facts['relations']):5d} rel  {source_id[:70]}", flush=True)
    return {"split": split, "namespace": namespace, "documents": len(rows),
            "seconds": round(time.perf_counter() - t_all, 1), "per_document": rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--namespace", default=None)
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    _lock = acquire_lock()
    ns = args.namespace or f"clausegraph-{args.split}"
    out = asyncio.run(ingest(args.split, ns, args.limit))
    dest = ROOT / f"results/{args.split}/ingest.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(f"{out['documents']} documents in {out['seconds']}s -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
