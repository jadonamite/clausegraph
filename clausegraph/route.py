"""Route a question to its contract through the graph, then rank that contract's clauses.

1. Route: entity search over Agreement and Party names for the part of the question that names the
   document ("Consider the Merger Agreement between Parent X and Target Y"). A Party hit is followed
   along PARTY_TO to its Agreement. The top agreement wins; its source file is the routed document.
2. Clauses: the routed agreement's sections (HAS_SECTION), each narrowed to its best window for the
   clause part of the question, best first; then the best windows anywhere in that document.
   Optionally, for each of the top `follow` sections, the clauses it points to: the sections it
   cites (REFERS_TO, "subject to Section 7.2") and the definitions of the terms it uses (USES ->
   DefinedTerm, v3 graph), each narrowed to its best window and placed directly after the section.
3. Then SelfGraph's own retrieval hits inside the routed document, then everything else, so nothing
   the plain walk found is lost.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from selfgraph import SelfGraph
from selfgraph.errors import StoreError

from .focus import Focus, _stem, question_part, terms
from .search import Hit, dedupe, search


@dataclass
class Route:
    agreement_id: str | None
    source_id: str | None
    path: list[str]          # e.g. ['Party: Kindred Biosciences, Inc.', 'PARTY_TO', 'Agreement: ...']
    score: float
    walk_failed: bool = False


def document_part(query: str) -> str:
    return query.split(";", 1)[0] if ";" in query else query


async def route(g: SelfGraph, query: str, k: int = 10) -> Route:
    res = await g.search(document_part(query), types=["Agreement", "Party"], kinds=["entity"], k=k)
    votes: dict[str, tuple[float, list[str]]] = {}
    for h in res.hits:
        ent = h.entity
        if ent is None:
            continue
        if ent.type == "Agreement":
            agreements = [(ent.id, [f"Agreement: {ent.name}"])]
        else:
            nb = await g.neighbors(ent.id, direction="out", types=["PARTY_TO"], limit=5)
            agreements = [(n.id, [f"Party: {ent.name}", "PARTY_TO", f"Agreement: {n.name}"])
                          for n in (x.entity for x in nb.neighbors) if n.type == "Agreement"]
        for aid, path in agreements:
            score, best = votes.get(aid, (0.0, path))
            votes[aid] = (score + h.score, best if score else path)
    if not votes:
        return Route(None, None, [], 0.0)
    aid, (score, path) = max(votes.items(), key=lambda kv: kv[1][0])
    agreement = await g.entities.get(aid)
    return Route(aid, (agreement.properties or {}).get("source_id"), path, score)


async def linked(g: SelfGraph, section_id: str, rel: str, f: Focus, q: set[str], width: int, per: int
                 ) -> list[tuple[int, int, str]]:
    """The `per` best windows among the entities a section links to over `rel`, best first."""
    nb = await g.neighbors(section_id, direction="out", types=[rel], limit=500)
    found = []
    for n in (x.entity for x in nb.neighbors):
        props = n.properties or {}
        if "start" not in props:
            continue
        s, e, sc = f.best_window(int(props["start"]), int(props["end"]), q, width)
        found.append((sc, s, e, n.name))
    found.sort(key=lambda x: -x[0])
    return [(s, e, name) for _, s, e, name in found[:per]]


async def clauses(g: SelfGraph, query: str, read, *, width: int = 600, depth: int = 2,
                  sections: int = 12, windows: int = 24, walk: bool = True,
                  xref: bool = False, defs: bool = False, follow: int = 3, per: int = 2,
                  ) -> tuple[list[Hit], Route, float]:
    t0 = time.perf_counter()
    r = await route(g, query)
    hits: list[Hit] = []
    if r.agreement_id and r.source_id:
        text = read(r.source_id)
        f = Focus(text)
        q = {_stem(w) for w in terms(question_part(query))}
        nb = await g.neighbors(r.agreement_id, direction="out", types=["HAS_SECTION"], limit=1000)
        scored = []
        for n in (x.entity for x in nb.neighbors):
            props = n.properties or {}
            if "start" not in props:
                continue
            s, e, sc = f.best_window(int(props["start"]), int(props["end"]), q, width)
            scored.append((sc, s, e, n))
        scored.sort(key=lambda x: -x[0])
        route_line = " -> ".join(r.path)
        for i, (sc, s, e, n) in enumerate(scored[:sections]):
            via = f"{route_line} -[HAS_SECTION]-> {n.name}"
            hits.append(Hit(r.source_id, s, e, "relation", via, "HAS_SECTION"))
            if i >= follow:
                continue
            for rel, on in (("REFERS_TO", xref), ("USES", defs)):
                if on:
                    for ls, le, name in await linked(g, n.id, rel, f, q, width, per):
                        hits.append(Hit(r.source_id, ls, le, "relation", f"{via} -[{rel}]-> {name}", rel))
        # Then the best windows anywhere in the routed document: covers clauses outside parsed sections.
        for s, e, sc in f.top_windows(q, width, windows):
            hits.append(Hit(r.source_id, s, e, "passage", f"{route_line} (document window)"))
    if walk:
        try:
            res = await search(g, query, depth=depth)
        except StoreError:
            # The node's 30 s query limit; keep the routed clauses and record that the walk was lost.
            r.walk_failed = True
            return dedupe(hits), r, time.perf_counter() - t0
        inside = [h for h in res.hits if h.source_id == r.source_id]
        outside = [h for h in res.hits if h.source_id != r.source_id]
        hits += inside + outside
    return dedupe(hits), r, time.perf_counter() - t0
