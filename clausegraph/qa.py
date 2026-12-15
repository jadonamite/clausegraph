"""Contract Q&A over the library graph: clause cards, amended wording, as-of dates, and plain refusals.

    python -m clausegraph.qa "Under the NEON distributor agreement, when does the term end?" [--as-of 1997-06-01]

1. Plan (NIM): the contract the question names, the clause topic, the terms to check, and an as-of date.
2. check_answerable on those terms: a question the library holds nothing about is refused plainly.
3. Route through the graph (Party -PARTY_TO-> Agreement); an amendment routes on to the agreement it
   AMENDS. No contract named: the question searches every contract.
4. Rank the contract's clauses: NIM cosine over the paper's 500-character chunks, fused (reciprocal rank)
   with the lexical best window of each parsed section. Amendments in force on the date add their text.
5. Clause cards: the section, the wording in force as of the date (HAS_WORDING), its version history,
   the defined terms it uses (USES) and the sections it cites (REFERS_TO), and the graph path to it.
6. Answer (NIM) from the numbered cards only, then selfgraph.check_citations on every sentence.

retrieve() is the retrieval step alone (no LLM); the benchmark scores exactly that.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache

import numpy as np
from selfgraph import SelfGraph, check_citations

from . import chunks, library, nim
from .focus import Focus, _stem, question_part, terms
from .route import Route, document_part, route

NAMESPACE = os.environ.get("CLAUSEGRAPH_NAMESPACE", library.NAMESPACE)
RRF_K = 60


@lru_cache(maxsize=512)
def read(source_id: str) -> str:
    return chunks.read(source_id)


@lru_cache(maxsize=512)
def focus_for(source_id: str) -> Focus:
    return Focus(read(source_id))


# ---------------------------------------------------------------- plan

PLAN_SYSTEM = """You read a question a lawyer asks about a library of contracts. Reply with one JSON object only:
{"contract": the words in the question that name a specific contract or its parties (e.g. "the distributor
 agreement between NEON Systems and Sybase"), or null when no specific contract is named,
 "topic": the clause topic asked about in 1-4 words (e.g. "termination", "governing law", "non-compete"),
 "terms": 1-4 short phrases from the question a contract would have to contain for the question to be
 answerable: party or contract names and the clause topic; never generic words like "agreement" or "contract",
 "as_of": an ISO date (YYYY-MM-DD) if the question asks about a past or future date ("as of 2005", "in March 2010"),
 else null}"""


@dataclass
class Plan:
    contract: str | None
    topic: str | None
    terms: list[str]
    as_of: str | None
    model: str | None = None


def heuristic_plan(question: str) -> Plan:
    doc = document_part(question) if ";" in question else None
    words = terms(question_part(question))
    return Plan(contract=doc, topic=" ".join(words[:3]) or None, terms=words[:4] or [question], as_of=None)


async def plan(question: str) -> Plan:
    try:
        text, model = await nim.chat(PLAN_SYSTEM, question, max_tokens=400)
        p = nim.parse_json(text)
    except (RuntimeError, ValueError, json.JSONDecodeError):
        return heuristic_plan(question)
    as_of = p.get("as_of")
    try:
        as_of = date.fromisoformat(as_of).isoformat() if as_of else None
    except (TypeError, ValueError):
        as_of = None
    ts = [t for t in (p.get("terms") or []) if isinstance(t, str) and t.strip()][:4]
    return Plan(contract=p.get("contract") or None, topic=p.get("topic") or None,
                terms=ts or heuristic_plan(question).terms, as_of=as_of, model=model)


# ---------------------------------------------------------------- library index

@dataclass
class Doc:
    agreement_id: str
    source_id: str
    name: str
    dated: str | None
    amendment: bool
    amendments: list[tuple[str, str, str | None]] = field(default_factory=list)  # (agreement id, source, effective)


_INDEX: dict[str, dict[str, Doc]] = {}


async def index(g: SelfGraph) -> dict[str, Doc]:
    """Every agreement in the namespace by id, each base agreement with the amendments that AMEND it."""
    if g.namespace in _INDEX:
        return _INDEX[g.namespace]
    docs: dict[str, Doc] = {}
    cursor = None
    while True:
        page = await g.entities.list(type="Agreement", cursor=cursor, limit=200)
        for a in page.items:
            p = a.properties or {}
            if p.get("source_id"):
                docs[a.id] = Doc(a.id, p["source_id"], a.name, p.get("dated"), bool(p.get("amendment")))
        cursor = page.next_cursor
        if not cursor:
            break
    for d in docs.values():
        if d.amendment:
            nb = await g.neighbors(d.agreement_id, direction="out", types=["AMENDS"], limit=5)
            for n in nb.neighbors:
                if n.entity.id in docs:
                    docs[n.entity.id].amendments.append((d.agreement_id, d.source_id, d.dated))
    _INDEX[g.namespace] = docs
    return docs


def _in_force(effective: str | None, as_of: str | None) -> bool:
    return not as_of or not effective or effective[:10] <= as_of[:10]


# ---------------------------------------------------------------- retrieval

@dataclass
class Candidate:
    source_id: str
    start: int
    end: int
    cos: float = 0.0
    lex: float = 0.0
    score: float = 0.0
    origin: str = "chunk"          # chunk | section
    section_id: str | None = None


@dataclass
class Retrieval:
    route: Route
    base: Doc | None
    candidates: list[Candidate]
    routed: bool
    sections: dict[str, object] = field(default_factory=dict)   # section id -> Entity, as of the date
    seconds: float = 0.0


async def query_vector(query: str) -> np.ndarray:
    return (await nim.embed([query], "query"))[0]


async def _sections(g: SelfGraph, agreement_id: str, as_of: str | None) -> dict[str, object]:
    nb = await g.neighbors(agreement_id, direction="out", types=["HAS_SECTION"], limit=2000, as_of=as_of)
    return {n.entity.id: n.entity for n in nb.neighbors if "start" in (n.entity.properties or {})}


def _fuse(cands: list[Candidate], w_lex: float) -> list[Candidate]:
    by_cos = sorted(range(len(cands)), key=lambda i: -cands[i].cos)
    by_lex = sorted(range(len(cands)), key=lambda i: -cands[i].lex)
    for r, i in enumerate(by_cos):
        cands[i].score = 1.0 / (RRF_K + r)
    if w_lex:
        for r, i in enumerate(by_lex):
            cands[i].score += w_lex / (RRF_K + r)
    return sorted(cands, key=lambda c: -c.score)


async def candidates_in(source_ids: list[str], qvec: np.ndarray, qterms: set[str]) -> list[Candidate]:
    docs = await chunks.with_vectors(source_ids)
    out = []
    for sid, c in docs.items():
        cos = c.vectors.astype(np.float32) @ qvec
        f = focus_for(sid)
        for (s, e), sc in zip(c.spans, cos):
            out.append(Candidate(sid, s, e, cos=float(sc), lex=f._score(read(sid)[s:e], qterms)))
    return out


def clause_part(query: str, contract: str | None) -> str:
    """What the question asks about the clause: the part after "Consider the X;", or the question with the
    words that name the contract taken out (they match the title page, not the clause)."""
    if ";" in query:
        return question_part(query)
    if contract:
        cut = re.sub(re.escape(contract), " ", query, flags=re.I)
        if cut != query and terms(cut):
            return " ".join(cut.split())
        names = {w for w in terms(contract)}
        kept = [w for w in query.split() if not (set(terms(w)) & names)]
        if terms(" ".join(kept)):
            return " ".join(kept)
    return query


def _max_cos(chunk_cands: list[Candidate], source_id: str, s: int, e: int) -> float:
    return max((c.cos for c in chunk_cands if c.source_id == source_id and c.start < e and s < c.end), default=0.0)


def _titled(docs: dict[str, "Doc"], name: str) -> "Doc | None":
    """The one base document whose title (its file name) holds every distinctive word of the name. Privacy
    policies were ingested with their first sentence as the agreement name, so the title is where
    "Groupon's privacy policy" is found."""
    words = {_stem(w) for w in terms(name.replace("'s", "")) if w not in _GENERIC}
    if not words:
        return None
    hits = [d for d in docs.values() if not d.amendment
            and words <= {_stem(w) for w in terms(Path(d.source_id).stem.replace("_", " "))}]
    return hits[0] if len(hits) == 1 else None


async def route_named(g: SelfGraph, name: str) -> Route:
    """Route a contract name: an exact title match first, then the graph's party and agreement routing."""
    d = _titled(await index(g), name)
    if d is not None:
        return Route(d.agreement_id, d.source_id, [f"Agreement: {Path(d.source_id).stem}"], 1.0)
    return await route(g, name)


async def retrieve(g: SelfGraph, query: str, *, as_of: str | None = None, contract: str | None = None,
                   qvec: np.ndarray | None = None, w_lex: float = 1.0, width: int = 600,
                   use_sections: bool = True, min_route: float = 0.0) -> Retrieval:
    """Route, then rank the routed contract's chunks and section windows. No LLM."""
    t0 = time.perf_counter()
    docs = await index(g)
    r = await route_named(g, contract or document_part(query)) if (contract or ";" in query) else Route(None, None, [], 0.0)
    base = docs.get(r.agreement_id) if r.agreement_id else None
    if base and base.amendment:
        # An amendment routes on to the agreement it amends: answers read the amended agreement.
        for d in docs.values():
            if any(a[0] == base.agreement_id for a in d.amendments):
                r.path = r.path + ["AMENDS", f"Agreement: {d.name}"]
                base = d
                break
    routed = base is not None and r.score >= min_route
    clause = clause_part(query, contract)
    qvec = qvec if qvec is not None else await query_vector(clause)
    qterms = {_stem(w) for w in terms(clause)}

    if not routed:
        # No contract named: every base contract (amendment text joins through the wording overlay).
        pool = [d.source_id for d in docs.values() if not d.amendment]
        cands = _fuse(await candidates_in(pool, qvec, qterms), w_lex)
        return Retrieval(r, None, cands, False, {}, time.perf_counter() - t0)

    sources = [base.source_id] + [a[1] for a in base.amendments if _in_force(a[2], as_of)]
    chunk_cands = await candidates_in(sources, qvec, qterms)
    secs = await _sections(g, base.agreement_id, as_of) if use_sections else {}
    win = []
    for sid, ent in secs.items():
        p = ent.properties or {}
        src = p.get("source_id") or base.source_id
        if src not in sources:
            continue
        s, e, lex = focus_for(src).best_window(int(p["start"]), int(p["end"]), qterms, width)
        win.append(Candidate(src, s, e, cos=_max_cos(chunk_cands, src, s, e), lex=lex, origin="section", section_id=sid))
    cands = _fuse(chunk_cands + win, w_lex)
    return Retrieval(r, base, cands, True, secs, time.perf_counter() - t0)


def spans(ret: Retrieval, pool_rest: list[Candidate] | None = None) -> list[tuple[str, int, int]]:
    """Ranked (file, start, end) for the scorer: the routed contract first, then anything else."""
    out = [(c.source_id, c.start, c.end) for c in ret.candidates]
    if pool_rest:
        seen = {c.source_id for c in ret.candidates}
        out += [(c.source_id, c.start, c.end) for c in pool_rest if c.source_id not in seen]
    return out


# ---------------------------------------------------------------- cards

async def _wording(g: SelfGraph, section_id: str, as_of: str | None):
    nb = await g.neighbors(section_id, direction="out", types=["HAS_WORDING"], limit=5, as_of=as_of)
    return nb.neighbors[0].entity if nb.neighbors else None


async def versions(g: SelfGraph, section_id: str) -> list[dict]:
    """Every wording a section has had, oldest first, with when it took effect and when it was replaced."""
    page = await g.relations.list(from_entity=section_id, include_invalidated=True, limit=100)
    out = []
    for rel in page.items:
        if rel.type not in ("HAS_WORDING", "AMENDED_BY"):
            continue
        w = await g.entities.get(rel.to_entity)
        p = w.properties or {}
        src = p.get("source_id")
        text = read(src)[int(p["start"]):int(p["end"])] if src and "start" in p else ""
        out.append({"wording_id": w.id, "relation": rel.type, "name": w.name, "kind": p.get("kind"),
                    "amendment": p.get("amendment"), "effective": p.get("effective"),
                    "replaced": rel.invalidated_at.date().isoformat() if rel.invalidated_at else None,
                    "source_id": src, "start": p.get("start"), "end": p.get("end"), "text": text})
    out.sort(key=lambda v: (v["effective"] or "", v["relation"]))
    return out


async def links(g: SelfGraph, section_id: str, source_id: str, limit: int = 12) -> dict:
    """The defined terms a section uses and the sections it cites, each with its text one tap away."""
    out = {"defined_terms": [], "refers_to": []}
    for rel, key in (("USES", "defined_terms"), ("REFERS_TO", "refers_to")):
        nb = await g.neighbors(section_id, direction="out", types=[rel], limit=limit)
        for n in nb.neighbors:
            p = n.entity.properties or {}
            snippet = read(source_id)[int(p["start"]):int(p["end"])][:1200] if "start" in p else ""
            out[key].append({"id": n.entity.id, "name": n.entity.name, "text": " ".join(snippet.split())})
    return out


def _section_at(secs: dict[str, object], source_id: str, s: int, e: int) -> str | None:
    """The innermost section whose span holds [s, e) in this file."""
    best, size = None, None
    for sid, ent in secs.items():
        p = ent.properties or {}
        if (p.get("source_id") or None) not in (None, source_id) or "start" not in p:
            continue
        a, b = int(p["start"]), int(p["end"])
        if a <= s and e <= b + 50 and (size is None or b - a < size):
            best, size = sid, b - a
    return best


async def _wording_owner(g: SelfGraph, base: Doc, src: str, s: int, e: int, secs: dict, as_of: str | None) -> str | None:
    """For a chunk of amendment text: the section whose wording (or added text) it falls in."""
    for sid, ent in secs.items():
        p = ent.properties or {}
        if p.get("source_id") == src and int(p["start"]) <= s < int(p["end"]):
            return sid
    for sid in secs:
        w = await _wording(g, sid, as_of)
        if w is None:
            continue
        p = w.properties or {}
        if p.get("source_id") == src and int(p["start"]) <= s < int(p["end"]):
            return sid
    return None


async def cards(g: SelfGraph, ret: Retrieval, *, as_of: str | None, k: int = 5, width: int = 1200) -> list[dict]:
    docs = await index(g)
    by_source = {d.source_id: d for d in docs.values()}
    out, seen = [], set()
    sec_cache: dict[str, dict] = {}
    for c in ret.candidates:
        if len(out) >= k:
            break
        base = ret.base or by_source.get(c.source_id)
        if base is None:
            continue
        if base.agreement_id not in sec_cache:
            sec_cache[base.agreement_id] = ret.sections if ret.base and base is ret.base else \
                await _sections(g, base.agreement_id, as_of)
        secs = sec_cache[base.agreement_id]
        # The innermost section holding the span: a parsed section can run past headings the parser missed.
        if c.source_id == base.source_id:
            sid = _section_at(secs, c.source_id, c.start, c.end) or c.section_id
        else:
            sid = c.section_id or await _wording_owner(g, base, c.source_id, c.start, c.end, secs, as_of)
            if sid is None:
                continue   # amendment boilerplate outside any operative paragraph
        # Across the library, one card per contract: the question is which contracts, not which clauses of one.
        key = (sid or (c.source_id, c.start // 2000)) if ret.base else base.agreement_id
        if key in seen:
            continue
        seen.add(key)
        new = await card(g, base, sid, c, as_of=as_of, n=len(out) + 1, route=ret.route if ret.base else None,
                         width=width, secs=secs)
        if len(new["text"]) < 80 or any(o["source_id"] == new["source_id"] and min(o["end"], new["end"]) - max(o["start"], new["start"])
               > 0.5 * (new["end"] - new["start"]) for o in out):
            continue   # the same text under another section's name
        out.append(new)
    return out


def _snap(text: str, lo: int, hi: int, start: int, end: int, width: int) -> tuple[int, int]:
    """Widen [start, end) to about `width` characters, mostly forward (a clause's operative words follow its
    first match), then snap both ends to a line or sentence boundary inside [lo, hi)."""
    grow = max(0, width - (end - start))
    start, end = max(lo, start - grow // 4), min(hi, end + grow - grow // 4)
    back = max(text.rfind("\n", lo, start + 1), text.rfind(". ", lo, start + 1))
    if back >= 0 and start - back < 300:
        start = back + 1
    fwd = [i for i in (text.find(". ", end - 1, hi), text.find("\n", end - 1, hi)) if i >= 0]
    if fwd and min(fwd) - end < 300:
        end = min(fwd) + 1
    while start < end and text[start].isspace():
        start += 1
    return start, end


_HEADING = re.compile(r"(?m)^[ \t]*(?:(?:Section|SECTION|Article|ARTICLE)[ \t]+)?(\d+(?:\.\d+)*)\.?[ \t]+([A-Z][A-Za-z][A-Za-z ,&/'-]{2,60}?)\s*(?:\.|$)")


def _label(ent, source: str, start: int, status: str, sec_start) -> str:
    """The card's name: the last heading in the text at or before the card, when it sits inside the parsed
    section (the parser misses some "Section 14.1 TERM." headings, so a parsed section can run past them)."""
    name = ent.name if ent is not None else None
    if status in ("amended", "added"):
        return name or "(added provision)"
    lo = int(sec_start) if sec_start is not None else max(0, start - 3000)
    text = read(source)
    last = None
    for m in _HEADING.finditer(text, lo, min(len(text), start + 80)):
        last = m
    if last and (name is None or not name.startswith(last.group(1))):
        return f"{last.group(1)} {last.group(2).strip()}" if not (name or "").startswith(last.group(1)) else name
    return name or "(passage outside a parsed section)"


async def card(g: SelfGraph, base: Doc, section_id: str | None, c: Candidate, *, as_of: str | None, n: int,
               route: Route | None, width: int, secs: dict) -> dict:
    ent = secs.get(section_id) if section_id else None
    if ent is None and section_id:
        ent = await g.entities.get(section_id)
    p = (ent.properties or {}) if ent else {}
    path = list(route.path) if route and route.path else [f"Agreement: {base.name}"]
    source, start, end = c.source_id, c.start, c.end
    status, history, link = "original", [], {"defined_terms": [], "refers_to": []}
    if ent is not None:
        path += ["HAS_SECTION", f"Section: {ent.name}"]
        history = await versions(g, section_id)
        w = await _wording(g, section_id, as_of)
        wp = (w.properties or {}) if w else {}
        if w is not None and wp.get("kind") not in (None, "original"):
            # The wording in force on the date is an amendment's: show that text, not the base agreement's.
            source, start, end = wp["source_id"], int(wp["start"]), int(wp["end"])
            status = "added" if p.get("added") else "amended"
            path += ["HAS_WORDING", f"Wording: {w.name}"]
        else:
            src = p.get("source_id") or base.source_id
            sec_s, sec_e = int(p["start"]), int(p["end"])
            if sec_e - sec_s <= int(width * 1.5):
                source, start, end = src, sec_s, sec_e       # short section: show all of it
            else:
                if source != src or not (sec_s <= start < sec_e):
                    source, start, end = src, sec_s, min(sec_e, sec_s + width)
                start, end = _snap(read(src), sec_s, sec_e, start, end, width)   # long one: around the match
            if any(v["kind"] not in ("original", None) and v["relation"] == "HAS_WORDING" for v in history):
                status = "original (later amended)"
        link = await links(g, section_id, p.get("source_id") or base.source_id)
    if status not in ("amended", "added"):
        # Stop at the next section that starts inside the window (a heading the parser missed is still a section).
        inner = [int(q["start"]) for q in ((e.properties or {}) for e in secs.values())
                 if "start" in q and (q.get("source_id") or base.source_id) == source and start + 200 < int(q["start"]) < end]
        end = min(inner, default=end)
    text = read(source)[start:end]
    notes = [v for v in history if v["relation"] == "AMENDED_BY" and _in_force(v["effective"], as_of)]
    return {
        "n": n, "contract": base.name, "agreement_id": base.agreement_id, "dated": base.dated,
        "section_id": section_id, "section": _label(ent, source, start, status, p.get("start")),
        "status": status, "source_id": source, "start": start, "end": end, "text": text.strip(),
        "versions": [{k: v[k] for k in ("wording_id", "name", "kind", "amendment", "effective", "replaced")}
                     for v in history if v["relation"] == "HAS_WORDING"],
        "amendment_notes": [{"name": v["name"], "effective": v["effective"], "text": " ".join(v["text"].split())[:800]}
                            for v in notes],
        "links": link, "path": path, "score": round(c.score, 4), "cosine": round(c.cos, 4),
    }


# ---------------------------------------------------------------- answer

ANSWER_SYSTEM = """You answer a lawyer's question using ONLY the numbered contract clauses given.
Rules:
- Every sentence ends with the clause number(s) it relies on, like [1] or [1, 3].
- Quote names, numbers, dates and durations exactly as the clause states them, in the clause's own capitalisation.
- A sentence about what the clauses do not say also ends with the numbers of the clauses it refers to.
- If a clause is marked as amended wording, it is the wording in force; say so when it matters.
- Use only the clauses that bear on the question; never mention the others.
- When the question asks which contracts do something, name each contract that does, one sentence each.
- If no clause answers the question, reply exactly: "The clauses found do not answer this question." [1]
- No preamble, no legal advice disclaimers, at most 6 sentences."""


async def gate(question: str, p: Plan, catalog: SelfGraph, as_of: str | None) -> tuple[str | None, dict]:
    """Refuse before retrieval when the library cannot hold the answer: check_answerable over the catalog finds
    none of the question's terms, or the contract the question names is not in the library. Returns the
    reason (None to answer) and the report."""
    ts = list(dict.fromkeys([*p.terms, *([p.contract] if p.contract else [])]))
    report = await catalog.check_answerable(question, terms=ts, as_of=as_of)
    rep = report.model_dump(mode="json")
    status = {t.term: t.status for t in report.terms}
    if report.verdict == "not_answerable" or all(v == "missing" for v in status.values()):
        return f"none of {', '.join(repr(t) for t in ts)} appears in any contract.", rep
    if p.contract and status.get(p.contract) == "missing":
        return f"no contract or party in the library matches {p.contract!r}.", rep
    return None, rep


# Words that describe a contract's kind or the parties' roles rather than name it.
_GENERIC = {"agreement", "contract", "services", "service", "between", "under", "consider", "parent", "target",
            "acquisition", "merger", "policy", "privacy", "inc", "llc", "corporation", "company", "ltd", "limited",
            "document", "incorporated", "holdings", "the", "non", "disclosure"}


async def _names_routed(g: SelfGraph, contract: str) -> bool:
    """The graph routes the contract phrase to an agreement whose opening text holds at least half of the
    phrase's distinctive words. On the test refusal set this accepts 85 of 100 real contract names and 2 of
    15 invented ones."""
    if _titled(await index(g), contract) is not None:
        return True
    r = await route(g, contract)
    if not r.source_id:
        return False
    head = read(r.source_id)[:6000].lower().replace("\u2019", "'")
    words = [w for w in terms(contract.replace("'s", "")) if w not in _GENERIC]
    return bool(words) and sum(w in head for w in words) / len(words) >= 0.5


async def screen(question: str, p: Plan, g: SelfGraph, catalog: SelfGraph, as_of: str | None) -> tuple[str | None, dict]:
    """The app's refusal decision before retrieval. A question that names a contract is answered when the
    graph routes the name to a contract in the library, and refused when it does not. A question that names
    none goes to check_answerable over the library catalog."""
    name = p.contract or (document_part(question) if ";" in question else None)
    if name:
        if await _names_routed(g, name):
            return None, {"verdict": "routed", "contract": name, "terms": []}
        _, rep = await gate(question, p, catalog, as_of)
        return f"no contract in the library matches {name!r}.", rep
    return await gate(question, p, catalog, as_of)


def refusal(question: str, reason: str, report: dict | None = None, **extra) -> dict:
    return {"question": question, "refused": True, "answer": f"No contract in the library covers this: {reason}",
            "reason": reason, "answerable": report, "cards": [], **extra}


def _checkable(text: str) -> str:
    """Evidence for the citation check. Some corpus text lost the space between words ("participatingBusiness
    Partners"); a copy with those words split apart is appended, so the words can be found. Nothing is removed."""
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return text if split == text else text + "\n" + split


def _quote(text: str, limit: int = 300) -> str:
    """A verbatim opening of a clause, cut at a sentence or clause boundary so each quote stands alone."""
    t = " ".join(text.split())
    if len(t) <= limit:
        return t.rstrip(".")
    cut = t[:limit]
    i = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[:i] if i > 80 else cut[: cut.rfind(" ")]).rstrip(".;,")


def _head(c: dict) -> str:
    """A card's header for the model and the citation check: contract, its date in words, section."""
    when = ""
    if c.get("dated"):
        try:
            d = date.fromisoformat(c["dated"][:10])
            when = f" (dated {d.strftime('%B')} {d.day}, {d.year})"
        except ValueError:
            pass
    return f"{c['contract']}{when} | {c['section']}"


async def ask(question: str, *, as_of: str | None = None, namespace: str = NAMESPACE, k: int = 5,
              g: SelfGraph | None = None, catalog: SelfGraph | None = None, use_llm: bool = True) -> dict:
    """catalog is the library's catalog namespace (library.build_catalog), where check_answerable runs."""
    t0 = time.perf_counter()
    if g is None or catalog is None:
        async with library.open_library(namespace, embeddings=False) as g2, \
                library.open_library(namespace + "-catalog", embeddings=False) as c2:
            return await ask(question, as_of=as_of, namespace=namespace, k=k, g=g2, catalog=c2, use_llm=use_llm)
    p = await plan(question) if use_llm else heuristic_plan(question)
    as_of = as_of or p.as_of
    reason, rep = await screen(question, p, g, catalog, as_of)
    if reason:
        return refusal(question, reason, rep, plan=p.__dict__, as_of=as_of, seconds=round(time.perf_counter() - t0, 2))
    ret = await retrieve(g, question, as_of=as_of, contract=p.contract)
    if p.contract and not ret.routed:
        return refusal(question, f"no contract matches {p.contract!r}.", rep, plan=p.__dict__, as_of=as_of,
                       seconds=round(time.perf_counter() - t0, 2))
    cs = await cards(g, ret, as_of=as_of, k=k)
    if not cs:
        return refusal(question, "no clause matched.", rep, plan=p.__dict__, as_of=as_of,
                       seconds=round(time.perf_counter() - t0, 2))
    evidence = [{"n": c["n"], "kind": "clause", "id": c["section_id"] or f"{c['source_id']}:{c['start']}",
                 "text": _checkable(f"{_head(c)}\n" + c["text"] + "\n" + "\n".join(x["text"] for x in c["amendment_notes"]))}
                for c in cs]
    model = None
    if use_llm:
        ctx = "\n\n".join(
            f"[{c['n']}] {_head(c)} | "
            f"{'AMENDED WORDING in force' if c['status'] in ('amended', 'added') else 'wording: ' + c['status']}\n"
            f"{c['text'][:2500]}" + "".join(f"\n  Amendment note ({x['effective']}): {x['text']}" for x in c['amendment_notes'])
            for c in cs)
        when = f"Answer as of {as_of}." if as_of else "Answer as the contracts stand today."
        try:
            text, model = await nim.chat(ANSWER_SYSTEM, f"{when}\nQuestion: {question}\n\nClauses:\n{ctx}", max_tokens=900)
            text = re.sub(r"(?s)<think>.*?</think>", "", text).strip()
        except RuntimeError:
            # The answer model is rate limited or down: still return the clauses, quoted, with a note.
            text = ("The answer model is busy; the clauses below answer the question. "
                    + " ".join(f"{_quote(c['text'])} [{c['n']}]." for c in cs[:3]))
    else:
        text = " ".join(f"{_quote(c['text'])} [{c['n']}]." for c in cs[:3])
    # A quoted answer is the clauses' own text; a per-sentence check would only flag the quotes' full stops.
    citations = (check_citations(text, evidence).model_dump(mode="json") if model else
                 {"ok": None, "quoted": True, "unknown": [], "uncited": [], "unsupported": []})
    return {"question": question, "refused": False, "answer": text, "as_of": as_of, "plan": p.__dict__,
            "answerable": rep, "routed": ret.routed, "route": ret.route.path, "cards": cs,
            "citations": citations, "model": model,
            "seconds": round(time.perf_counter() - t0, 2)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--as-of")
    ap.add_argument("--namespace", default=NAMESPACE)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    out = asyncio.run(ask(args.question, as_of=args.as_of, namespace=args.namespace, use_llm=not args.no_llm))
    if args.json:
        print(json.dumps(out, indent=1, default=str))
        return 0
    print(out["answer"], "\n")
    for c in out["cards"]:
        print(f"[{c['n']}] {c['contract'][:60]} | {c['section'][:50]} | {c['status']}"
              f" | {c['source_id'][-40:]}:{c['start']}-{c['end']}")
        print("    " + " -> ".join(c["path"])[:220])
        if c["versions"]:
            print("    versions: " + "; ".join(f"{v['kind']}@{v['effective']}" + (f" (replaced {v['replaced']})" if v['replaced'] else "")
                                         for v in c["versions"]))
    if not out["refused"]:
        print(f"\ncitations ok: {out['citations']['ok']}  ({out['seconds']} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
