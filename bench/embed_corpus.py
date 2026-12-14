"""Embed a split's documents (RCTS 500-character chunks) and its questions with the NIM model, into
the shared cache. Rate-limited; resumable, since cached texts are skipped.

    python bench/embed_corpus.py --split test
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clausegraph import chunks, nim  # noqa: E402


async def main_async(split: str, extra: list[str]) -> None:
    data = json.loads((ROOT / f"data/splits/{split}.json").read_text())
    docs = sorted(set(data["documents"]) | set(extra))
    t0 = time.perf_counter()
    n = sum(len(chunks.split(d).texts) for d in docs)
    print(f"{split}: {len(docs)} documents, {n} chunks, model {nim.EMBED_MODEL}", flush=True)
    await chunks.with_vectors(docs, progress=True)
    await nim.embed([t["query"] for t in data["tests"]], "query", progress=True)
    print(f"done in {time.perf_counter() - t0:.0f}s", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--extra", nargs="*", default=[], help="more corpus documents, e.g. amendment families")
    args = ap.parse_args()
    asyncio.run(main_async(args.split, args.extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
