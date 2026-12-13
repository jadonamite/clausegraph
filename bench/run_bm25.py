"""BM25 over the paper's chunks (recursive character splitter, 500 characters, no overlap).

A keyless lexical baseline on exactly the chunks the paper's vector baseline embeds, so it
isolates ranking from chunking. Scored with the official scorer.

    python bench/run_bm25.py --split dev
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))
from score import load_split, save_ranked, score, table  # noqa: E402

SEPARATORS = ["\n\n", "\n", "!", "?", ".", ":", ";", ",", " ", ""]  # as in the paper's baseline.py


def chunks_of(text: str) -> list[tuple[int, int]]:
    splitter = RecursiveCharacterTextSplitter(separators=SEPARATORS, chunk_size=500, chunk_overlap=0,
                                              length_function=len, is_separator_regex=False, strip_whitespace=False)
    spans, pos = [], 0
    for piece in splitter.split_text(text):
        spans.append((pos, pos + len(piece)))
        pos += len(piece)
    assert pos == len(text)
    return spans


def selfgraph_chunks_of(text: str) -> list[tuple[int, int]]:
    """The exact chunks SelfGraph stores (512 tokens, 64 overlap), as spans."""
    from selfgraph.extraction import chunk_text
    return [(c.start_offset, c.end_offset) for c in chunk_text(text)]


def tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--chunks", default="rcts500", choices=["rcts500", "selfgraph"])
    args = ap.parse_args()
    split_fn = chunks_of if args.chunks == "rcts500" else selfgraph_chunks_of
    split = json.loads((ROOT / f"data/splits/{args.split}.json").read_text())
    rows, gts = load_split(args.split)
    index: list[tuple[str, int, int]] = []
    corpus_tokens = []
    for f in split["documents"]:
        text = (ROOT / "data/corpus" / f).read_text()
        for s, e in split_fn(text):
            index.append((f, s, e))
            corpus_tokens.append(tokens(text[s:e]))
    bm25 = BM25Okapi(corpus_tokens)
    ranked, lat = [], []
    for t in rows:
        t0 = time.perf_counter()
        scores = bm25.get_scores(tokens(t["query"]))
        top = np.argsort(-scores)[:64]
        ranked.append([index[i] for i in top])
        lat.append(time.perf_counter() - t0)
    save_ranked(ROOT / f"results/raw/{args.split}/bm25_{args.chunks}.json", rows, ranked, lat)
    out = score(gts, ranked, lat, {"config": {"chunks": len(index)}, "cost_usd_per_query": 0.0})
    dest = ROOT / f"results/{args.split}/bm25_{args.chunks}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(table(out, f"bm25 {args.chunks}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
