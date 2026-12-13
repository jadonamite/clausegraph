"""Check that citation checking accepts a grounded answer and rejects an invented one.

Runs one dev question through the graph, then:
  extractive answer (the cited clauses themselves)  -> report.ok must be True
  the same answer plus a sentence citing [1] with a number and a name no clause holds -> must be flagged
  a sentence with no citation -> must be listed as uncited
"""

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clausegraph.answer import answer  # noqa: E402
from clausegraph.graph import open_graph  # noqa: E402
from clausegraph.search import dedupe, search  # noqa: E402


async def main() -> int:
    q = json.loads((ROOT / "data/splits/dev.json").read_text())["tests"][0]["query"]
    async with open_graph("clausegraph-dev-v2") as g:
        res = await search(g, q)
    hits = dedupe(res.hits)
    if not hits:
        print("no hits; ingest the dev split first")
        return 1
    grounded = answer(hits)
    invented = answer(hits, generated=grounded.text + "\nThe fee is 4,750,000 dollars payable to Zyxwv Holdings [1].")
    uncited = answer(hits, generated=grounded.text + "\nThis clause survives termination.")
    print("question:", q[:120])
    print("grounded ok:", grounded.report.ok)
    print("invented flagged:", [u.missing for u in invented.report.unsupported])
    print("uncited listed:", uncited.report.uncited)
    ok = (grounded.report.ok and not invented.report.ok and invented.report.unsupported
          and "This clause survives termination." in uncited.report.uncited and len(uncited.report.uncited) == 1)
    print("CITATIONS", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
