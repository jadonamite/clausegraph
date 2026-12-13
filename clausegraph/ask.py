"""Ask a question about the contracts in a namespace.

    python -m clausegraph.ask "Consider the NDA between X and Y; may the recipient share with employees?"

Prints the cited clauses, the graph path that reached each one, its exact place in the source
file, and the citation check. --json prints the same as one object, which is what the web app reads.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from functools import lru_cache

from .answer import answer
from .focus import focus
from .graph import ROOT, open_graph
from .search import Hit, dedupe, search


@lru_cache(maxsize=256)
def _read(source_id: str) -> str:
    return (ROOT / "data/corpus" / source_id).read_text()


async def ask(question: str, namespace: str, depth: int = 2, clauses: int = 5, width: int = 600) -> dict:
    async with open_graph(namespace) as g:
        res = await search(g, question, depth=depth)
    hits = dedupe(res.hits)
    via = {(h.source_id, h.start, h.end): h for h in hits}
    focused = focus(question, [(h.source_id, h.start, h.end) for h in hits], _read, width=width, top=10)

    # Carry each focused window's graph path from the hit it was cut from.
    def origin(f: str, s: int, e: int):
        for (hf, hs, he), h in via.items():
            if hf == f and hs <= s and e <= he:
                return h
        return None

    picked, seen = [], set()
    for f, s, e in focused:
        if (f, s, e) in seen:
            continue
        seen.add((f, s, e))
        h = origin(f, s, e)
        picked.append(Hit(f, s, e, h.kind if h else "passage", h.via if h else "", h.rel_type if h else ""))
        if len(picked) == clauses:
            break
    ans = answer(picked, limit=clauses)
    return {
        "question": question,
        "answer": ans.text,
        "clauses": [{k: ev[k] for k in ("n", "source_id", "start", "end", "kind", "via", "text")} for ev in ans.evidence],
        "citations": ans.report.model_dump(mode="json"),
        "seconds": round(res.seconds, 2),
        "tiers": res.tiers,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--namespace", default="clausegraph-dev-v2")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    out = asyncio.run(ask(args.question, args.namespace, args.depth))
    if args.json:
        print(json.dumps(out, indent=1))
        return 0
    print(out["answer"], "\n")
    for c in out["clauses"]:
        print(f"[{c['n']}] {c['source_id']} chars {c['start']}-{c['end']}  via {c['kind']}: {c['via'][:100]}")
    cit = out["citations"]
    print(f"\ncitations ok: {cit['ok']}  ({out['seconds']} s, {out['tiers']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
