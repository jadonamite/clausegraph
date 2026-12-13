"""Control for the graph router: the same two stages with no graph.

Stage 1 picks the document by BM25 between the question's document part ("Consider the X Agreement
between A and B") and each document's opening 20,000 characters. Stage 2 returns that document's best
windows (clausegraph/focus.py), exactly as the routed pipeline does when it has no sections.

    python bench/run_twostage.py --split dev
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from clausegraph.focus import Focus, _stem, question_part, terms  # noqa: E402
from clausegraph.route import document_part  # noqa: E402
from score import load_split, save_ranked, score, table  # noqa: E402


def toks(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--head", type=int, default=20000)  # best of 1k..full on dev
    ap.add_argument("--windows", type=int, default=24)
    ap.add_argument("--width", type=int, default=600)
    args = ap.parse_args()
    rows, gts = load_split(args.split)
    docs = json.loads((ROOT / f"data/splits/{args.split}.json").read_text())["documents"]
    texts = {d: (ROOT / "data/corpus" / d).read_text() for d in docs}
    bm25 = BM25Okapi([toks(texts[d][: args.head]) for d in docs])
    focus_cache: dict[str, Focus] = {}
    ranked, lat, routed_ok = [], [], 0
    for t in rows:
        t0 = time.perf_counter()
        doc = docs[int(np.argmax(bm25.get_scores(toks(document_part(t["query"])))))]
        f = focus_cache.setdefault(doc, Focus(texts[doc]))
        q = {_stem(w) for w in terms(question_part(t["query"]))}
        ranked.append([(doc, s, e) for s, e, _ in f.top_windows(q, args.width, args.windows)])
        lat.append(time.perf_counter() - t0)
        routed_ok += doc in {s["file_path"] for s in t["snippets"]}
    save_ranked(ROOT / f"results/raw/{args.split}/twostage_bm25.json", rows, ranked, lat)
    out = score(gts, ranked, lat, {"config": vars(args), "cost_usd_per_query": 0.0,
                                   "routed_to_gold": routed_ok / len(rows)})
    (ROOT / f"results/{args.split}/twostage_bm25.json").write_text(json.dumps(out, indent=1))
    print(table(out, "two-stage bm25 (no graph)"))
    print(f"routed to the gold contract: {routed_ok}/{len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
