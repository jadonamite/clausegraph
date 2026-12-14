"""The contract library: every contract in one SelfGraph namespace, with amendments as clause versions.

    python -m clausegraph.library --split test --with-families

Graph, on top of the v3 facts (agreements, parties, sections, defined terms, REFERS_TO, USES):

- Wording: one exact span of contract text. Section -HAS_WORDING-> Wording carries the clause's text
  with event_time set to when that text took effect. The schema caps a section at one current wording
  (`max_count: 1`) and the graph runs with contradiction="supersede", so an amendment's new wording
  retires the old one and `as_of` reads return the wording in force on that date.
- Amendment -AMENDS-> Agreement, dated by the amendment's effective date. Sections an amendment adds
  are new Section entities with an `added` date; partial edits are Section -AMENDED_BY-> Wording notes.
- Schema synonyms and certified definitions form the ontology `check_answerable` grounds questions in.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

from selfgraph import HydraDBStore, SelfGraph

from . import amend, nim
from .graph import SCHEMA, URI, _slug, doc_key, facts_for, token
from .ingest import acquire_lock
from .parse import Span, parse

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = "clausegraph-app"

FAMILIES = [
    "cuad/FEDERATEDGOVERNMENTINCOMESECURITIESINC_04_28_2020-EX-99.SERV AGREE-SERVICES AGREEMENT.txt",
    "cuad/FEDERATEDGOVERNMENTINCOMESECURITIESINC_04_28_2020-EX-99.SERV AGREE-SERVICES AGREEMENT_AMENDMENT.txt",
    "cuad/FEDERATEDGOVERNMENTINCOMESECURITIESINC_04_28_2020-EX-99.SERV AGREE-SERVICES AGREEMENT_SECONDAMENDMENT.txt",
    "cuad/NEONSYSTEMSINC_03_01_1999-EX-10.5-DISTRIBUTOR AGREEMENT_New.txt",
    "cuad/NEONSYSTEMSINC_03_01_1999-EX-10.5-DISTRIBUTOR AGREEMENT_Amendment.txt",
]

# Clause topics lawyers ask about (CUAD's categories, merger and NDA terms), as certified definitions
# on Section, each with the words people use for it. check_answerable grounds a question's topic here.
TOPICS: dict[str, list[str]] = {
    "termination": ["terminate", "termination for convenience", "cancellation", "cancel", "early termination"],
    "term": ["duration", "renewal", "expiration", "expiry", "auto-renewal", "renewal term", "initial term"],
    "governing law": ["choice of law", "jurisdiction", "venue", "applicable law"],
    "confidentiality": ["confidential information", "non-disclosure", "nda", "disclosure", "receiving party", "disclosing party"],
    "non-compete": ["noncompete", "non-competition", "exclusivity", "exclusive", "restrictive covenant"],
    "non-solicitation": ["no-solicit", "non-solicit", "solicitation", "poaching", "no-hire"],
    "indemnification": ["indemnity", "indemnify", "hold harmless", "defend"],
    "limitation of liability": ["liability cap", "cap on liability", "consequential damages", "uncapped liability", "damages"],
    "assignment": ["anti-assignment", "change of control", "transfer", "successors"],
    "payment": ["fees", "royalty", "royalties", "price", "pricing", "minimum commitment", "revenue sharing", "compensation"],
    "intellectual property": ["ip ownership", "license grant", "license", "licence", "ownership", "work product", "trademark", "copyright", "patent"],
    "warranty": ["warranties", "warranty duration", "representations", "guarantee"],
    "insurance": ["coverage", "insured"],
    "audit": ["audit rights", "books and records", "inspection"],
    "notice": ["notices", "address for notice", "notice period", "written notice"],
    "most favored nation": ["mfn", "most favoured nation"],
    "right of first refusal": ["rofr", "rofo", "right of first offer", "first negotiation"],
    "material adverse effect": ["mae", "mac", "material adverse change"],
    "termination fee": ["break fee", "breakup fee", "reverse termination fee"],
    "closing conditions": ["conditions to closing", "condition precedent", "closing"],
    "no-shop": ["no shop", "go-shop", "superior proposal", "acquisition proposal", "fiduciary out"],
    "covenants": ["interim operating covenants", "ordinary course", "conduct of business"],
    "dispute resolution": ["arbitration", "mediation", "litigation", "disputes"],
    "survival": ["survive", "survives"],
    "amendment": ["amended", "amendments", "modification", "waiver"],
    "services": ["scope of services", "deliverables", "statement of work", "service levels"],
}


def schema() -> dict:
    s = json.loads(json.dumps(SCHEMA))
    for e in s["entities"]:
        if e["name"] == "Section":
            e["definitions"] = [
                {"name": name, "expression": f"Section about {name}", "synonyms": syn, "certified": True}
                for name, syn in TOPICS.items()
            ]
        if e["name"] == "Agreement":
            e["synonyms"] += ["agreement", "deal", "merger agreement", "amendment"]
    s["entities"].append({"name": "Wording", "synonyms": ["text", "language", "provision text", "clause text"]})
    s["relations"] += [
        {"type": "HAS_WORDING", "from": {"types": ["Section"], "max_count": 1}, "to": {"types": ["Wording"]}},
        {"type": "AMENDED_BY", "from": {"types": ["Section", "Agreement"]}, "to": {"types": ["Wording"]}},
        {"type": "AMENDS", "from": {"types": ["Agreement"]}, "to": {"types": ["Agreement"]}},
    ]
    return s


def open_library(namespace: str = NAMESPACE, *, embeddings: bool = True) -> SelfGraph:
    """The library graph: fuzzy party resolution, supersede on wording, and NIM embeddings for reranking."""
    return SelfGraph(
        store=HydraDBStore(URI, auth=("neo4j", token())),
        namespace=namespace,
        schema=schema(),
        schema_mode="strict",
        contradiction="supersede",
        resolver="fuzzy",
        level="balanced",
        max_tier="balanced",
        embedder=nim.NimEmbedder("passage") if embeddings else None,
    )


def _iso(d: date | None) -> str | None:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).isoformat() if d else None


def _ev(text: str, s: Span, source_id: str | None = None) -> list[dict]:
    e = {"quote": text[s.start: s.end][:2000], "start_offset": s.start, "end_offset": s.end}
    if source_id:
        e["source_id"] = source_id
    return [e]


_NEXT_SECTION = re.compile(r"(?m)^[ \t]*(?:(?:Section|SECTION|Article|ARTICLE)[ \t]+)?[0-9IVX]+(?:\.[0-9]+)*\.?[ \t]+[A-Z]")


def locate(text: str, op: amend.Operation) -> Span | None:
    """Find the amended provision in the base agreement's text: by number ("Section 14.1") or by caption."""
    if op.target_kind in ("Section", "Article", "Paragraph", "Clause") and op.target:
        num = re.escape(op.target.split("(")[0])
        m = re.search(rf"(?m)^[ \t]*(?:(?:Section|SECTION|Article|ARTICLE)[ \t]+)?{num}\.?[ \t]+(?=[A-Z\"“])", text)
        if not m:
            return None
        nxt = _NEXT_SECTION.search(text, m.end() + 5)
        return Span(m.start(), nxt.start() if nxt else len(text))
    if op.target_kind == "Exhibit section":
        i = text.lower().find(op.target.lower())
        if i < 0:
            return None
        j = re.search(r"\n\s*\n(?=\s*(?:\d+\.\s+)?[A-Z][A-Za-z ,&/-]{3,60}\.\s)", text[i + len(op.target):])
        return Span(i, i + len(op.target) + (j.start() if j else len(text) - i - len(op.target)))
    if op.target_kind in ("Exhibit", "Schedule"):
        m = re.search(rf"(?im)^[ \t]*{op.target_kind}[ \t]+{re.escape(op.target)}\b", text)
        return Span(m.start(), len(text)) if m else None
    return None


async def find_base(g: SelfGraph, am: amend.Amendment, amend_source: str, text: str) -> tuple[str, str] | None:
    """The agreement an amendment amends, found through the graph: its parties route to agreements,
    and the one of the named kind that is not itself an amendment wins."""
    preamble = re.sub(r"\s+", " ", text[am.start: am.start + 1500])
    res = await g.search(f"{am.base_kind} {preamble}", types=["Agreement", "Party"], kinds=["entity"], k=20)
    votes: dict[str, float] = {}
    for h in res.hits:
        ent = h.entity
        if ent is None:
            continue
        ids = [ent.id] if ent.type == "Agreement" else [
            n.entity.id for n in (await g.neighbors(ent.id, direction="out", types=["PARTY_TO"], limit=10)).neighbors]
        for aid in ids:
            votes[aid] = votes.get(aid, 0.0) + h.score
    for aid, _ in sorted(votes.items(), key=lambda kv: -kv[1]):
        a = await g.entities.get(aid)
        props = a.properties or {}
        src = props.get("source_id")
        if not src or src == amend_source or props.get("amendment"):
            continue
        if am.base_kind and am.base_kind.lower() not in (a.name or "").lower() + " " + props.get("title", "").lower():
            continue
        return aid, src
    return None


async def ingest_document(g: SelfGraph, source_id: str) -> dict:
    text = (ROOT / "data/corpus" / source_id).read_text()
    c = parse(text)
    facts = facts_for(source_id, text, c, links=True)
    am = amend.parse_amendment(text) if amend.is_amendment(text) else None
    dated = am.effective if am else amend.agreement_date(text)
    agreement = facts["entities"][0]
    agreement["properties"].update({"dated": dated.isoformat() if dated else None, "amendment": bool(am),
                                    "chars": len(text)})
    if am:
        agreement["name"] = f"{am.title}: " + agreement["name"].split(": ", 1)[-1]
    res = await g.insert.text(text, source_id=source_id, facts=facts, replace_source=True, event_time=_iso(dated))
    return {"source_id": source_id, "amendment": bool(am), "dated": dated.isoformat() if dated else None,
            "entities": len(facts["entities"]), "relations": len(facts["relations"]),
            "warnings": sorted({w.code for w in res.warnings})}


async def apply_amendment(g: SelfGraph, source_id: str) -> dict:
    """Write an amendment's clause versions against the agreement it amends."""
    text = (ROOT / "data/corpus" / source_id).read_text()
    am = amend.parse_amendment(text)
    if not am or not am.operations:
        return {"source_id": source_id, "error": "not an amendment"}
    base = await find_base(g, am, source_id, text)
    if not base:
        return {"source_id": source_id, "error": f"no {am.base_kind!r} found for this amendment"}
    base_id, base_src = base
    base_text = (ROOT / "data/corpus" / base_src).read_text()
    base_agreement = await g.entities.get(base_id)
    base_date = (base_agreement.properties or {}).get("dated") or (am.base_dated.isoformat() if am.base_dated else None)
    bkey, akey = doc_key(base_src), doc_key(source_id)
    amendment_id = f"agreement:{akey}"
    eff = _iso(am.effective)
    sections = {n.entity.id: n.entity for n in
                (await g.neighbors(base_id, direction="out", types=["HAS_SECTION"], limit=2000)).neighbors}

    entities, base_rel, new_rel = [], [], []
    new_rel.append({"from_entity": amendment_id, "type": "AMENDS", "to_entity": base_id,
                    "evidence": _ev(text, Span(am.start, min(len(text), am.start + 600)), source_id), "event_time": eff})
    applied = []
    for i, op in enumerate(am.operations):
        wid = f"wording:{akey}-{i}"
        span = locate(base_text, op) if op.target else None
        kind = op.kind
        if kind == "replace" and span is None:
            kind = "add"  # "adding a new Section 15.11": nothing in the base to replace
        entities.append({"id": wid, "type": "Wording", "name": f"{am.title}, paragraph {i + 1}: {op.heading}"[:200],
                         "properties": {"source_id": source_id, "start": op.wording.start, "end": op.wording.end,
                                        "effective": am.effective.isoformat() if am.effective else None,
                                        "kind": kind, "amendment": am.title}})
        sid = None
        label = f"{op.target_kind} {op.target}".strip() if op.target_kind != "Exhibit section" else op.target
        if span is not None:
            # Reuse a parsed section that starts at the located provision; otherwise add one.
            for s_id, s in sections.items():
                p = s.properties or {}
                if "start" in p and abs(int(p["start"]) - span.start) < 40:
                    sid = s_id
                    break
            if sid is None:
                sid = f"section:{bkey}-amd-{_slug(op.target_kind + ' ' + op.target)}"
                entities.append({"id": sid, "type": "Section", "name": label,
                                 "properties": {"number": op.target, "start": span.start, "end": span.end}})
                base_rel.append({"from_entity": base_id, "type": "HAS_SECTION", "to_entity": sid,
                                 "evidence": _ev(base_text, span, base_src), "event_time": _iso_s(base_date)})
        if kind == "replace" and sid is not None and span is not None:
            orig = f"wording:{bkey}-{_slug(sid.rsplit(':', 1)[-1])}"
            entities.append({"id": orig, "type": "Wording", "name": f"Original wording of {sections[sid].name if sid in sections else label}",
                             "properties": {"source_id": base_src, "start": span.start, "end": span.end,
                                            "effective": base_date, "kind": "original", "amendment": None}})
            base_rel.append({"from_entity": sid, "type": "HAS_WORDING", "to_entity": orig,
                             "evidence": _ev(base_text, span, base_src), "event_time": _iso_s(base_date)})
            new_rel.append({"from_entity": sid, "type": "HAS_WORDING", "to_entity": wid,
                            "evidence": _ev(text, op.wording, source_id), "event_time": eff})
        elif kind == "add":
            # A provision the amendment adds: a new section of the base agreement from the effective date.
            add_id = f"section:{bkey}-add-{akey}-{i}"
            entities.append({"id": add_id, "type": "Section",
                             "name": f"{op.heading or 'Added provision'} (added by {am.title})"[:200],
                             "properties": {"number": "", "added": am.effective.isoformat() if am.effective else None,
                                            "source_id": source_id, "start": op.wording.start, "end": op.wording.end}})
            new_rel.append({"from_entity": base_id, "type": "HAS_SECTION", "to_entity": add_id,
                            "evidence": _ev(text, op.wording, source_id), "event_time": eff})
            new_rel.append({"from_entity": add_id, "type": "HAS_WORDING", "to_entity": wid,
                            "evidence": _ev(text, op.wording, source_id), "event_time": eff})
            sid = add_id
        else:
            new_rel.append({"from_entity": sid or base_id, "type": "AMENDED_BY", "to_entity": wid,
                            "evidence": _ev(text, op.paragraph, source_id), "event_time": eff})
        applied.append({"kind": kind, "target": op.target, "section": sid, "located": span is not None})

    # The original wording goes in first, dated to the base agreement, so supersede retires it and not the new text.
    # Neither call passes a source_id: every evidence row names its document itself, so SelfGraph stores it as a
    # manual statement. Re-ingesting a document with replace_source then leaves the versions alone (with the
    # document as the call's source, its own re-ingest retired every wording the plain text does not state).
    if base_rel:
        await g.insert.facts({"entities": [e for e in entities if e["id"].startswith(("section:", f"wording:{bkey}"))],
                              "relations": base_rel})
    res = await g.insert.facts({"entities": [e for e in entities if not e["id"].startswith(f"wording:{bkey}")],
                                "relations": new_rel})
    return {"source_id": source_id, "amends": base_src, "effective": am.effective.isoformat() if am.effective else None,
            "operations": applied, "warnings": sorted({w.code for w in res.warnings})}


def topic_of(name: str) -> str | None:
    """The ontology topic a section heading names, if any ("14.2 TERMINATION" -> termination)."""
    low = " " + re.sub(r"[^a-z]+", " ", name.lower()) + " "
    best = None
    for topic, syn in TOPICS.items():
        for w in [topic, *syn]:
            if f" {w.replace('-', ' ')} " in low and (best is None or len(w) > best[1]):
                best = (topic, len(w))
    return best[0] if best else None


async def build_catalog(namespace: str = NAMESPACE) -> dict:
    """The library's catalog in its own namespace: agreements, parties, and the sections whose headings name
    an ontology topic, with the same ids, dates and evidence as the library. check_answerable reads the
    catalog: on the full library graph (tens of thousands of sections, terms and USES links) every untyped
    seed scan takes about 25 s, while the catalog answers in about a second."""
    t0 = time.perf_counter()
    entities, relations = [], []
    async with open_library(namespace, embeddings=False) as g:
        agreements, cursor = [], None
        while True:
            page = await g.entities.list(type="Agreement", cursor=cursor, limit=200)
            agreements += page.items
            cursor = page.next_cursor
            if not cursor:
                break
        for a in agreements:
            p = a.properties or {}
            src = p.get("source_id")
            if not src:
                continue
            text = (ROOT / "data/corpus" / src).read_text()
            when = _iso_s(p.get("dated"))
            entities.append({"id": a.id, "type": "Agreement", "name": a.name, "aliases": a.aliases[:6],
                             "properties": {k: p.get(k) for k in ("source_id", "title", "dated", "amendment")}})
            for n in (await g.neighbors(a.id, direction="in", types=["PARTY_TO"], limit=50)).neighbors:
                entities.append({"id": n.entity.id, "type": "Party", "name": n.entity.name, "aliases": n.entity.aliases[:6]})
                relations.append({"from_entity": n.entity.id, "type": "PARTY_TO", "to_entity": a.id, "event_time": when,
                                  "evidence": [{"quote": n.entity.name[:200], "source_id": src}]})
            for n in (await g.neighbors(a.id, direction="out", types=["HAS_SECTION", "AMENDS"], limit=3000)).neighbors:
                e = n.entity
                if e.type == "Agreement":
                    continue
                topic = topic_of(e.name)
                sp = e.properties or {}
                if not topic or "start" not in sp:
                    continue
                s_src = sp.get("source_id") or src
                s_text = text if s_src == src else (ROOT / "data/corpus" / s_src).read_text()
                entities.append({"id": e.id, "type": "Section", "name": e.name,
                                 "properties": {"topic": topic, "added": sp.get("added")}})
                span = Span(int(sp["start"]), min(int(sp["end"]), int(sp["start"]) + 400))
                relations.append({"from_entity": a.id, "type": "HAS_SECTION", "to_entity": e.id,
                                  "event_time": _iso_s(sp.get("added")) or when, "evidence": _ev(s_text, span, s_src)})
    async with open_library(namespace + "-catalog", embeddings=False) as cat:
        res = await cat.insert.facts({"entities": entities, "relations": relations})
    return {"namespace": namespace + "-catalog", "entities": len(entities), "relations": len(relations),
            "seconds": round(time.perf_counter() - t0, 1), "warnings": sorted({w.code for w in res.warnings})}


def _iso_s(d: str | None) -> str | None:
    return f"{d}T00:00:00+00:00" if d else None


async def build(docs: list[str], namespace: str, start: int = 1, readiness: bool = False) -> dict:
    rows, t0 = [], time.perf_counter()
    texts = {d: (ROOT / "data/corpus" / d).read_text() for d in docs}
    amendments = [d for d in docs if amend.is_amendment(texts[d])]
    order = [d for d in docs if d not in amendments] + amendments
    async with open_library(namespace, embeddings=False) as g:
        for i, d in enumerate(order, 1):
            if i < start:
                continue
            t = time.perf_counter()
            r = await ingest_document(g, d)
            rows.append(r)
            print(f"[{i}/{len(order)}] {time.perf_counter() - t:6.1f}s {r['entities']:5d} ent {r['relations']:5d} rel"
                  f"{'  AMENDMENT' if r['amendment'] else ''}  {d[:70]}", flush=True)
        versions = []
        for d in amendments:
            v = await apply_amendment(g, d)
            versions.append(v)
            print(f"amendment {d[:60]}: {json.dumps(v)[:400]}", flush=True)
        # Readiness lints the whole namespace; on the full library that scan runs for many minutes.
        ready = (await g.readiness()).model_dump(mode="json") if readiness else None
    return {"namespace": namespace, "documents": len(rows), "seconds": round(time.perf_counter() - t0, 1),
            "amendments": versions, "per_document": rows, "readiness": ready}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--with-families", action="store_true", help="add the amendment families in FAMILIES")
    ap.add_argument("--namespace", default=NAMESPACE)
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--only", nargs="*", help="ingest just these documents")
    ap.add_argument("--readiness", action="store_true", help="run SelfGraph's readiness report at the end (slow)")
    ap.add_argument("--catalog", action="store_true", help="only (re)build the catalog check_answerable reads")
    args = ap.parse_args()
    if args.catalog:
        print(json.dumps(asyncio.run(build_catalog(args.namespace))))
        return 0
    _lock = acquire_lock()
    docs = args.only or sorted(json.loads((ROOT / f"data/splits/{args.split}.json").read_text())["documents"])
    if args.with_families:
        docs = sorted(set(docs) | set(FAMILIES))
    out = asyncio.run(build(docs, args.namespace, args.start, args.readiness))
    out["catalog"] = asyncio.run(build_catalog(args.namespace))
    dest = ROOT / "results/library.json"
    dest.write_text(json.dumps(out, indent=1, default=str))
    print(f"{out['documents']} documents in {out['seconds']}s -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
