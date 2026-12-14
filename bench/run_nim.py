"""Plain vector search vs ClauseGraph retrieval, on the same NIM embedder, chunks and scorer.

    python bench/run_nim.py --split dev --method vector
    python bench/run_nim.py --split dev --method clausegraph --w-lex 1.0 [--no-sections]

vector       the paper's baseline with NIM vectors: RCTS 500-character chunks of every document in the
             split, ranked by cosine to the question, top 64.
clausegraph  qa.retrieve, no LLM: the graph routes the question to its contract (Party -PARTY_TO->
             Agreement), then that contract's chunks and section windows are ranked by the same cosine,
             fused with lexical rank (w_lex, 0 = cosine only). The vector ranking of every other document
             follows, so a misrouted question still returns what plain search would.

Both read vectors from the shared cache (bench/embed_corpus.py fills it). Candidates are restricted to
the split's documents. Writes results/<split>/nim_<label>.json (scores) and results/raw/<split>/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from clausegraph import chunks, library, nim, qa  # noqa: E402
from score import load_split, save_ranked, score, table  # noqa: E402

NAMESPACES = {"test": library.NAMESPACE, "dev": "clausegraph-dev-app"}
TOP = 64


async def vectors(split: dict) -> tuple[list[tuple[str, int, int]], np.ndarray, np.ndarray]:
    docs = await chunks.with_vectors(sorted(split["documents"]))
    spans = [(sid, s, e) for sid, c in docs.items() for s, e in c.spans]
    mat = np.concatenate([c.vectors for c in docs.values()]).astype(np.float32)
    q = await nim.embed([t["query"] for t in split["tests"]], "query")
    return spans, mat, q


def rejected(spans: list[tuple[str, int, int]], mat: np.ndarray) -> dict:
    zero = int((np.abs(mat).sum(axis=1) == 0).sum())
    db = sqlite3.connect(ROOT / ".cache/embeddings.sqlite")
    try:
        screened = db.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
    except sqlite3.Error:
        screened = None
    return {"chunks": len(spans), "zero_vectors": zero, "content_screen_rejections_in_cache": screened}


async def run(split_name: str, method: str, w_lex: float, sections: bool, label: str) -> dict:
    split = json.loads((ROOT / f"data/splits/{split_name}.json").read_text())
    rows, gts = load_split(split_name)
    spans, mat, qv = await vectors(split)
    in_split = set(split["documents"])
    ranked, lat, routed_right, routed = [], [], 0, 0
    if method == "vector":
        for i in range(len(rows)):
            t0 = time.perf_counter()
            sims = mat @ qv[i]
            top = np.argsort(-sims)[:TOP]
            ranked.append([spans[j] for j in top])
            lat.append(time.perf_counter() - t0)
    else:
        async with library.open_library(NAMESPACES[split_name], embeddings=False) as g:
            for i, t in enumerate(rows):
                t0 = time.perf_counter()
                ret = await qa.retrieve(g, t["query"], qvec=qv[i], w_lex=w_lex, use_sections=sections)
                own = [(c.source_id, c.start, c.end) for c in ret.candidates if c.source_id in in_split]
                sims = mat @ qv[i]
                routed_src = ret.base.source_id if ret.routed else None
                rest = [spans[j] for j in np.argsort(-sims)[: TOP * 4] if spans[j][0] != routed_src]
                ranked.append((own + rest)[: TOP * 4])
                lat.append(time.perf_counter() - t0)
                gold = {s["file_path"] for s in t["snippets"]}
                if ret.routed:
                    routed += 1
                    routed_right += ret.base.source_id in gold
                if (i + 1) % 50 == 0:
                    print(f"  {i + 1}/{len(rows)}", flush=True)
    extra = {"method": method, "label": label, "w_lex": w_lex, "sections": sections, "model": nim.EMBED_MODEL,
             "embedding": rejected(spans, mat)}
    if method != "vector":
        extra["routing"] = {"routed": routed, "right_contract": routed_right, "queries": len(rows)}
    out = score(gts, ranked, lat, extra)
    save_ranked(ROOT / f"results/raw/{split_name}/nim_{label}.json", rows, ranked, lat)
    dest = ROOT / f"results/{split_name}/nim_{label}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(table(out, f"{label} ({split_name})"))
    print(table(out, f"{label} ({split_name})", by="by_k"))
    if "routing" in extra:
        print("routing:", extra["routing"])
    print("embedding:", extra["embedding"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--method", default="vector", choices=["vector", "clausegraph"])
    ap.add_argument("--w-lex", type=float, default=1.0)
    ap.add_argument("--no-sections", action="store_true")
    ap.add_argument("--label")
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    label = args.label or (args.method if args.method == "vector" else
                           f"cg_lex{args.w_lex:g}{'_nosec' if args.no_sections else ''}")
    asyncio.run(run(args.split, args.method, args.w_lex, not args.no_sections, label))
    return 0


if __name__ == "__main__":
    sys.exit(main())
