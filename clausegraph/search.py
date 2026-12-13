"""Turn a SelfGraph retrieval into ranked clause spans, each with the graph path that reached it."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from selfgraph import SelfGraph


@dataclass
class Hit:
    source_id: str
    start: int
    end: int
    kind: str            # "relation" or "passage"
    via: str             # the relation line, e.g. "7.2 Termination -[REFERS_TO]-> 1.1 Definitions", or the chunk id
    rel_type: str = ""


@dataclass
class SearchResult:
    query: str
    hits: list[Hit]
    tiers: dict
    seconds: float
    records: int
    evidence: list = field(default_factory=list)  # numbered retrieve evidence, for check_citations


async def _source_of(g: SelfGraph, sv: str, cache: dict) -> str | None:
    if sv not in cache:
        node = await g.store.get_node(g.namespace, "SourceVersion", sv)
        cache[sv] = node.get("source_id") if node else None
    return cache[sv]


async def search(
    g: SelfGraph,
    query: str,
    *,
    depth: int = 2,
    strategy: str | None = None,
    rerank: str | None = None,
    k: int = 20,
    max_nodes: int = 200,
    budget_tokens: int = 6000,
    passages: bool = True,
    relation_types: tuple[str, ...] | None = None,
    concurrency: int = 16,
) -> SearchResult:
    t0 = time.perf_counter()
    out = await g.retrieve(query, depth=depth, strategy=strategy, rerank=rerank, k=k,
                           max_nodes=max_nodes, budget_tokens=budget_tokens, numbered=True)
    sv_cache: dict[str, str | None] = {}
    sem = asyncio.Semaphore(concurrency)

    async def expand(rec) -> list[Hit]:
        async with sem:
            if rec.kind == "relation":
                rel_type = rec.text.split("-[", 1)[1].split("]->", 1)[0] if "-[" in rec.text else ""
                if relation_types and rel_type not in relation_types:
                    return []
                page = await g.relations.evidence(rec.id, limit=20)
                return [Hit(ev.source_id, ev.start_offset, ev.end_offset, "relation", rec.text, rel_type)
                        for ev in page.items if ev.start_offset is not None and ev.end_offset is not None]
            if rec.kind == "passage" and passages:
                node = await g.store.get_node(g.namespace, "Chunk", rec.id)
                if not node:
                    return []
                source_id = await _source_of(g, rec.id.split(":chunk:")[0], sv_cache)
                return [Hit(source_id, node["start_offset"], node["end_offset"], "passage", rec.id)] if source_id else []
            return []

    # Reads run concurrently; results keep the retrieval's record order.
    per_record = await asyncio.gather(*(expand(r) for r in out.context_records))
    hits = [h for group in per_record for h in group]
    return SearchResult(query=query, hits=hits, tiers=out.tiers, seconds=time.perf_counter() - t0,
                        records=len(out.context_records), evidence=out.evidence or [])


def dedupe(hits: list[Hit]) -> list[Hit]:
    """Keep rank order; drop a hit wholly inside an earlier one from the same file."""
    kept: list[Hit] = []
    for h in hits:
        if any(k.source_id == h.source_id and k.start <= h.start and h.end <= k.end for k in kept):
            continue
        kept.append(h)
    return kept
