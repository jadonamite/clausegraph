"""Answer a question from retrieved clauses, citing each one, and check every citation.

Evidence records are numbered clause texts read from the source file at the exact span the graph
returned, so `check_citations` tests each cited sentence against the contract's own words: every
number and name in it must appear in a clause it cites. Without an LLM the answer is extractive
(the clauses themselves); a generated answer goes through the same check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from selfgraph import check_citations

from .graph import ROOT
from .search import Hit


@dataclass
class Answer:
    text: str
    evidence: list[dict]      # {n, kind, id, text, source_id, start, end, via}
    report: object            # selfgraph CitationReport


def evidence_for(hits: list[Hit], limit: int = 5, corpus: Path | None = None) -> list[dict]:
    corpus = corpus or ROOT / "data/corpus"
    out, cache = [], {}
    for h in hits[:limit]:
        if h.source_id not in cache:
            cache[h.source_id] = (corpus / h.source_id).read_text()
        text = cache[h.source_id][h.start : h.end]
        out.append({"n": len(out) + 1, "kind": h.kind, "id": f"{h.source_id}:{h.start}-{h.end}", "text": text,
                    "source_id": h.source_id, "start": h.start, "end": h.end, "via": h.via})
    return out


def extractive(evidence: list[dict], max_chars: int = 600) -> str:
    """Quote each clause, every sentence carrying its [n], since citations are checked per sentence."""
    lines = []
    for ev in evidence:
        clause = " ".join(ev["text"].split())
        if len(clause) > max_chars:
            cut = clause.rfind(". ", 0, max_chars)
            clause = clause[: cut + 1] if cut > 0 else clause[:max_chars]
        for sentence in re.split(r"(?<=[.!?])\s+", clause):
            if sentence.strip():
                lines.append(f"{sentence.strip()} [{ev['n']}]")
    return "\n".join(lines)


def answer(hits: list[Hit], generated: str | None = None, limit: int = 5) -> Answer:
    evidence = evidence_for(hits, limit)
    text = generated if generated is not None else extractive(evidence)
    report = check_citations(text, [{"n": e["n"], "kind": e["kind"], "id": e["id"], "text": e["text"]} for e in evidence])
    return Answer(text=text, evidence=evidence, report=report)
