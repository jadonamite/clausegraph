"""Check that a SelfGraph passage maps back to an exact character span of its source file.

Inserts one document into HydraDB through SelfGraph, retrieves passages for a query,
reads each chunk's stored offsets from the graph, and asserts that
source_text[start:end] equals the stored chunk text exactly (CRLF line endings included).
"""

import asyncio
import sys
from pathlib import Path

from selfgraph import HydraDBStore, SelfGraph

ROOT = Path(__file__).resolve().parents[1]
URI = "bolt://127.0.0.1:7687"
TOKEN = (ROOT / ".hydradb/auth-token").read_text().strip()

SAMPLE = (
    "MASTER SERVICES AGREEMENT\r\n\r\n"
    "1. Term. This Agreement commences on the Effective Date and continues for three (3) years.\r\n\r\n"
    "2. Termination for Convenience. Either party may terminate this Agreement upon ninety (90) days "
    "written notice to the other party.\r\n\r\n"
    "3. Governing Law. This Agreement is governed by the laws of the State of Delaware.\r\n"
)


# Long enough to split into several chunks, so later chunks have non-zero offsets.
DOC = "".join(SAMPLE.replace("1. Term", f"{n}.1 Term") for n in range(1, 41))


async def chunk_props(g: SelfGraph, ns: str, chunk_ids: list[str]) -> list[dict]:
    """Read each chunk node through SelfGraph's own store, which maps ids onto HydraDB."""
    out = []
    for cid in chunk_ids:
        node = await g.store.get_node(ns, "Chunk", cid)
        if node is not None:
            out.append({"id": cid, "p": node})
    return out


async def main() -> int:
    source_id = "probe/msa.txt"
    async with SelfGraph(store=HydraDBStore(URI, auth=("neo4j", TOKEN)), namespace="span-probe", level="light") as g:
        await g.insert.text(DOC, source_id=source_id, replace_source=True)
        res = await g.search("terminate upon ninety days written notice", kinds=["passage"], k=5)
        hits = [h for h in res.hits if h.kind == "passage"]
        props = await chunk_props(g, "span-probe", [h.id for h in hits])
    print("passage hits:", len(hits))
    if not hits:
        return 1
    print("first hit:", hits[0].id, "score", round(hits[0].score, 3))

    ok = len(props) == len(hits)
    if not ok:
        print(f"FOUND {len(props)} chunk nodes for {len(hits)} hits")
    for row in props:
        p = row["p"]
        s, e = p.get("start_offset"), p.get("end_offset")
        if s is None or e is None:
            print("NO OFFSETS on chunk", row["id"])
            ok = False
            continue
        exact = DOC[s:e] == p["text"]
        print(f"chunk {row['id']}: [{s}:{e}] raw slice equals stored text: {exact}")
        ok = ok and exact
    ok = ok and any(r["p"]["start_offset"] > 0 for r in props)
    print("SPAN MAPPING", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
