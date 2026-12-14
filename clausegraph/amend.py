"""Read an amendment: its effective date, the agreement it amends, and what each operative paragraph does.

An operative paragraph is a numbered paragraph after the "NOW, THEREFORE" line. Each one becomes:

- replace: "amended to read in its entirety", "deleted in its entirety and replaced with",
  "amended and restated": the quoted or following text is the target's new wording.
- add: "amended to add", "supplemented with", "adding ... a new Section": new wording, no prior version.
- modify: any other change to a named target (a partial edit); the paragraph is shown with the original.

Paragraphs that name no target (recitals of effect, counterparts, governing law of the amendment
itself) are kept as modify notes on the agreement as a whole.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .parse import Span

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], 1)}

_DATE = re.compile(
    r"(?i)(?:(?P<d1>\d{1,2})(?:st|nd|rd|th)?\s+day\s+of\s+(?P<m1>[a-z]+),?\s+(?P<y1>\d{4}))"
    r"|(?:(?P<m2>january|february|march|april|may|june|july|august|september|october|november|december)"
    r"\s+(?P<d2>\d{1,2}),?\s+(?P<y2>\d{4}))")
_EFFECTIVE = re.compile(r"(?i)\b(?:dated|effective|made\s+and\s+entered\s+into|entered\s+into|made)\b[^.;]{0,40}?\bas\s+of\b")
# An amendment's own title: upper case, at the start of a line, e.g. "SECOND AMENDMENT TO SERVICES AGREEMENT".
_HEADING = re.compile(r"(?m)^[ \t]*(?P<title>(?:[A-Z]+[ \t]+)?AMENDMENT(?:[ \t]+NO\.[ \t]*\d+)?[ \t]+TO[ \t]+(?:[A-Z&-]+[ \t]+){0,5}AGREEMENT)\b")
_OPERATIVE = re.compile(r"(?i)now,?\s+therefore")
_PARA = re.compile(r"(?m)(?:^|(?<=\s))(?P<n>\d{1,2})\.\s+(?=[A-Z])")
_TARGET = re.compile(
    r"(?P<kind>Section|Article|Paragraph|Clause)s?\s+(?P<num>[0-9IVX]+(?:\.[0-9]+)*(?:\([a-z0-9]+\))*)"
    r"|section\s+of\s+(?:Exhibit|Schedule)\s+\w+[^\"“]{0,60}?entitled\s+[\"“](?P<title>[^\"”]+)[\"”]"
    r"|(?P<xkind>Exhibit|Schedule)\s+(?P<xnum>[A-Z0-9]{1,3})\b")
_REPLACE = re.compile(r"(?i)read\s+in\s+(?:its|their)\s+entirety|deleted\s+in\s+(?:its|their)\s+entirety\s+and\s+replaced|amended\s+and\s+restated|replaced\s+(?:in\s+its\s+entirety\s+)?(?:with|by)\s+the\s+following")
_ADD = re.compile(r"(?i)amended\s+to\s+add|supplemented\s+(?:with|by)|by\s+adding|is\s+hereby\s+added|insert(?:ing|ed)\s+(?:a\s+)?new")
_FOLLOWS = re.compile(r"(?i)(?:as\s+follows|the\s+following)\s*:\s*")


@dataclass
class Operation:
    kind: str                 # replace | add | modify
    target: str               # "14.1", "Administration and Risk Management", or "" for the whole agreement
    target_kind: str          # "Section", "Article", "Exhibit section", ""
    heading: str              # the operative paragraph's own caption, e.g. "AMENDMENT OF TERM"
    paragraph: Span           # the whole operative paragraph
    wording: Span             # the new wording (replace/add) or the paragraph (modify)


@dataclass
class Amendment:
    title: str
    effective: date | None
    base_kind: str            # "Distributor Agreement", "Services Agreement"
    base_dated: date | None
    start: int                # where the amendment itself begins in the file
    operations: list[Operation] = field(default_factory=list)


def parse_date(s: str) -> date | None:
    m = _DATE.search(s)
    if not m:
        return None
    if m.group("y1"):
        month, day, year = MONTHS.get(m.group("m1").lower()), int(m.group("d1")), int(m.group("y1"))
    else:
        month, day, year = MONTHS[m.group("m2").lower()], int(m.group("d2")), int(m.group("y2"))
    try:
        return date(year, month, day) if month else None
    except ValueError:
        return None


def agreement_date(text: str, start: int = 0) -> date | None:
    """The 'dated / effective / made as of <date>' of the first such phrase after start."""
    m = _EFFECTIVE.search(text, start, start + 6000)
    return parse_date(text[m.end(): m.end() + 60]) if m else None


def is_amendment(text: str) -> bool:
    """A document whose own title is an amendment and that amends an agreement it names."""
    a = parse_amendment(text)
    return bool(a and a.base_kind and a.operations)


def parse_amendment(text: str) -> Amendment | None:
    head = _HEADING.search(text)
    if not head:
        return None
    start = head.start("title")
    title = re.sub(r"\s+", " ", head.group("title")).strip()
    effective = agreement_date(text, start)
    # "that certain Distributor Agreement dated as of January 1, 1996"
    ref = re.search(r"(?i)(?:that\s+certain|the)\s+((?:[A-Z][\w&-]*\s+){0,5}Agreement)\s*,?\s*dated\s+(?:and\s+effective\s+)?as\s+of\s+([^()\";]{0,40})",
                    text[start:])
    base_kind = ref.group(1).strip() if ref else ""
    base_dated = parse_date(ref.group(2)) if ref else None
    am = Amendment(title, effective, base_kind, base_dated, start)

    op = _OPERATIVE.search(text, start)
    if not op:
        return am
    body_start = text.find(":", op.end())
    body_start = op.end() if body_start < 0 or body_start - op.end() > 600 else body_start + 1
    paras = [m for m in _PARA.finditer(text, body_start)]
    # Keep the run of consecutively numbered paragraphs from 1: section numbers quoted inside a
    # paragraph ("1.11", "(2)") do not start a new one.
    run, expect = [], 1
    for m in paras:
        if int(m.group("n")) == expect:
            run.append(m)
            expect += 1
    sig = re.search(r"(?i)IN\s+WITNESS\s+WHEREOF", text[body_start:])
    end_all = body_start + sig.start() if sig else len(text)
    for i, m in enumerate(run):
        p_end = run[i + 1].start() if i + 1 < len(run) else end_all
        p_end = min(p_end, end_all)
        if m.start() >= end_all:
            break
        para = text[m.start(): p_end]
        cap = re.match(r"\d{1,2}\.\s+([A-Z][^.]{2,80})\.", para)
        heading = cap.group(1).strip() if cap else ""
        f = _FOLLOWS.search(para)
        # The target is named before the new wording; references inside the new wording are not targets.
        scope = para[cap.end() if cap else 0: f.start() if f else len(para)]
        named = [x for x in _TARGET.finditer(scope) if x.group("title")]
        t = named[0] if named else _TARGET.search(scope)
        target, target_kind = "", ""
        if t:
            if t.group("xkind"):
                target, target_kind = t.group("xnum"), t.group("xkind").title()
            elif t.group("title"):
                target, target_kind = t.group("title").strip(), "Exhibit section"
            else:
                target, target_kind = t.group("num"), t.group("kind").title().removesuffix("s")
        kind = "replace" if _REPLACE.search(para) else "add" if _ADD.search(para) else "modify"
        if kind in ("replace", "add") and f:
            w0 = m.start() + f.end()
            wording = Span(w0, p_end)
        else:
            wording = Span(m.start(), p_end)
        # Strip quote marks wrapping the new wording.
        while wording.start < wording.end and text[wording.start] in " \n\t\"“":
            wording = Span(wording.start + 1, wording.end)
        while wording.end > wording.start and text[wording.end - 1] in " \n\t\"”":
            wording = Span(wording.start, wording.end - 1)
        am.operations.append(Operation(kind, target, target_kind, heading, Span(m.start(), p_end), wording))
    return am
