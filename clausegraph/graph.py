"""The contract graph: schema, connection, and the facts one contract contributes."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from selfgraph import HydraDBStore, SelfGraph

from .parse import Contract

ROOT = Path(__file__).resolve().parents[1]
URI = os.environ.get("HYDRADB_URI", "bolt://127.0.0.1:7687")

SCHEMA = {
    "entities": [
        {"name": "Agreement", "synonyms": ["contract", "document"]},
        {"name": "Party", "synonyms": ["company", "counterparty"]},
        {"name": "Section", "synonyms": ["clause", "provision", "article"]},
        {"name": "DefinedTerm", "synonyms": ["definition", "term"]},
    ],
    "relations": [
        {"type": "PARTY_TO", "from": {"types": ["Party"]}, "to": {"types": ["Agreement"]}},
        {"type": "HAS_SECTION", "from": {"types": ["Agreement"]}, "to": {"types": ["Section"]}},
        {"type": "DEFINES", "from": {"types": ["Section", "Agreement"]}, "to": {"types": ["DefinedTerm"]}},
        {"type": "REFERS_TO", "from": {"types": ["Section"]}, "to": {"types": ["Section"]}},
    ],
}


def token() -> str:
    return (ROOT / ".hydradb/auth-token").read_text().strip()


def open_graph(namespace: str, level: str = "balanced", **kw) -> SelfGraph:
    """A graph on the local HydraDB node. No LLM and no embedder: max_tier caps every capability at balanced."""
    return SelfGraph(
        store=HydraDBStore(URI, auth=("neo4j", token())),
        namespace=namespace,
        schema=SCHEMA,
        schema_mode="strict",
        level=level,
        max_tier="balanced",
        **kw,
    )


def doc_key(source_id: str) -> str:
    return hashlib.sha256(source_id.encode()).hexdigest()[:12]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "x"


def facts_for(source_id: str, text: str, c: Contract) -> dict:
    """Entities and relations for one contract, each relation citing the exact span it rests on."""
    key = doc_key(source_id)
    agreement = f"agreement:{key}"
    title = c.title or source_id.rsplit("/", 1)[-1]
    # The agreement is named by what the document says it is and who signs it, so a question naming
    # the parties reaches it. File names are never used.
    party_names = [p.name for p in c.parties]
    name = (f"{c.kind or title}: " + "; ".join(party_names))[:300] if party_names else (c.kind or title)
    entities = [{"id": agreement, "type": "Agreement", "name": name, "aliases": party_names[:6],
                 "properties": {"source_id": source_id, "title": title}}]
    relations = []

    def ev(span) -> list[dict]:
        return [{"quote": text[span.start : span.end][:2000], "start_offset": span.start, "end_offset": span.end}]

    for i, p in enumerate(c.parties):
        pid = f"party:{key}-{i}"
        entities.append({"id": pid, "type": "Party", "name": p.name, "aliases": p.aliases})
        relations.append({"from_entity": pid, "type": "PARTY_TO", "to_entity": agreement, "evidence": ev(p.span)})

    by_number: dict[str, str] = {}
    for i, s in enumerate(c.sections):
        sid = f"section:{key}-{i}"
        label = f"{s.number} {s.heading}".strip() or f"Section {i}"
        entities.append({"id": sid, "type": "Section", "name": label,
                         "properties": {"number": s.number, "start": s.span.start, "end": s.span.end}})
        relations.append({"from_entity": agreement, "type": "HAS_SECTION", "to_entity": sid, "evidence": ev(s.span)})
        by_number.setdefault(s.number, sid)

    for d in c.definitions:
        tid = f"definedterm:{key}-{_slug(d.term)}"
        if not any(e["id"] == tid for e in entities):
            entities.append({"id": tid, "type": "DefinedTerm", "name": d.term})
        src = f"section:{key}-{d.section_index}" if d.section_index is not None else agreement
        relations.append({"from_entity": src, "type": "DEFINES", "to_entity": tid, "evidence": ev(d.span)})

    seen = set()
    for x in c.crossrefs:
        if x.section_index is None or x.target not in by_number:
            continue
        src, dst = f"section:{key}-{x.section_index}", by_number[x.target]
        if src == dst or (src, dst, x.span.start) in seen:
            continue
        seen.add((src, dst, x.span.start))
        relations.append({"from_entity": src, "type": "REFERS_TO", "to_entity": dst, "evidence": ev(x.span)})
    return {"entities": entities, "relations": relations}
