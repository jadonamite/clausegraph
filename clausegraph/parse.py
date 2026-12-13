"""Read the structure of a contract from its text alone: title, parties, sections, defined terms,
cross-references. Every item carries the exact character span it came from.

Deterministic and model-free. File names are never read, so the graph knows only what the
document itself says.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

Q_OPEN = "\"“”'‘"
Q_CLOSE = "\"”“'’"


@dataclass
class Span:
    start: int
    end: int


@dataclass
class Section:
    number: str          # "7.2", "VII", "" when unnumbered
    heading: str         # "Termination"
    span: Span           # heading line through the character before the next section
    heading_span: Span


@dataclass
class Definition:
    term: str
    span: Span           # the defining sentence
    section_index: int | None


@dataclass
class CrossRef:
    target: str          # section number cited, "7.2"
    span: Span           # the citing sentence
    section_index: int | None


@dataclass
class Party:
    name: str
    aliases: list[str]
    span: Span


@dataclass
class Contract:
    title: str
    title_span: Span
    kind: str = ""
    parties: list[Party] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    definitions: list[Definition] = field(default_factory=list)
    crossrefs: list[CrossRef] = field(default_factory=list)


# A heading: "ARTICLE VII", "Section 7.2 Termination", "7.2. Termination.", "12. GOVERNING LAW"
_HEADING = re.compile(
    r"^[ \t]*(?:(?P<kw>ARTICLE|Article|SECTION|Section)[ \t]+(?P<kwnum>[IVXLC]+|\d+(?:\.\d+)*)\.?"
    r"|(?P<num>\d{1,2}(?:\.\d{1,2}){0,3})\.?(?=[ \t]+[A-Z“\"(]))"
    r"[ \t]*(?P<head>[^\n]{0,120})$",
    re.MULTILINE,
)
# The same keyword heading inside a long line, after a run of spaces (merger agreements flatten lines).
_INLINE_HEADING = re.compile(
    r"(?:(?<=\n)|(?<=[ \t]{2}))(?P<kw>ARTICLE|Article|SECTION|Section)[ \t]+(?P<kwnum>[IVXLC]+|\d+(?:\.\d+)*)\.?"
    r"(?:[ \t]+(?P<head>[A-Z][^.\n]{0,100}?))?(?=[ \t]{2}|[.\n]|$)"
)
_SENTENCE = re.compile(r"[^.;\n]*(?:[.;](?!\d)|\n|$)")
_DEFINES = re.compile(
    rf"[{Q_OPEN}](?P<term>[A-Z][^{Q_CLOSE}\n]{{1,60}})[{Q_CLOSE}][ \t]*(?:\([^)]{{0,40}}\)[ \t]*)?"
    r"(?:shall[ \t]+(?:have[ \t]+the[ \t]+meaning|mean)|means|has[ \t]+the[ \t]+meaning|is[ \t]+defined|includes)"
)
_INLINE_DEF = re.compile(
    rf"\((?:each[ \t]+|together[ \t]+|collectively[ \t]+|individually[ \t]+)?(?:the[ \t]+|a[ \t]+|an[ \t]+)?"
    rf"[{Q_OPEN}](?P<term>[A-Z][^{Q_CLOSE}\n]{{1,60}})[{Q_CLOSE}]"
)
_XREF = re.compile(r"\b(?:Section|Sections|Article|Clause|Paragraph)s?[ \t]+(?P<n>\d+(?:\.\d+)*|[IVXLC]+)\b")
_PARTY_ROLE = re.compile(
    rf"(?P<name>[A-Z][A-Za-z0-9&.'’\-]*(?:[ \t]+(?:[A-Z][A-Za-z0-9&.'’\-]*|of|and|de|du|la|&),?){{0,8}})"
    rf"[ \t]*,?[ \t]*(?:\n[ \t]*)?(?:an?[ \t]+[^()\n]{{0,160}}?)?"
    rf"\((?:hereinafter[ \t]+(?:referred[ \t]+to[ \t]+as[ \t]+)?)?(?:the[ \t]+)?[{Q_OPEN}](?P<role>[A-Z][^{Q_CLOSE}\n]{{1,40}})[{Q_CLOSE}]"
)
_PREAMBLE = re.compile(r"(?i)\b(?:is[ \t]+(?:made|entered)|made[ \t]+and[ \t]+entered|entered[ \t]+into|by[ \t]+and[ \t]+(?:between|among))\b")
_ROLE_WORDS = {
    "company", "parent", "merger sub", "purchaser", "buyer", "seller", "acquirer", "target", "licensor",
    "licensee", "distributor", "supplier", "customer", "franchisee", "franchisor", "recipient",
    "discloser", "disclosing party", "receiving party", "consultant", "client", "provider", "vendor",
    "contractor", "manufacturer", "reseller", "agent", "sub", "lender", "borrower", "employer", "employee",
}
_NOT_PARTY = {"agreement", "effective date", "parties", "party", "confidential information", "purpose"}


def _sentence_at(text: str, pos: int) -> Span:
    start = max(text.rfind(".", 0, pos), text.rfind("\n", 0, pos), text.rfind(";", 0, pos)) + 1
    m = _SENTENCE.match(text, pos)
    end = m.end() if m else len(text)
    while start < pos and text[start] in " \t":
        start += 1
    return Span(start, max(end, pos + 1))


def _section_index(sections: list[Section], pos: int) -> int | None:
    found = None
    for i, s in enumerate(sections):
        if s.span.start <= pos:
            found = i
        else:
            break
    return found


def _title(text: str) -> tuple[str, Span]:
    for m in re.finditer(r"[^\n]+", text[:4000]):
        line = m.group().strip()
        if len(line) >= 4 and re.search(r"[A-Za-z]{3}", line) and not line.lower().startswith(("exhibit", "execution", "page")):
            return line[:160], Span(m.start(), m.end())
    return "", Span(0, 0)


def _sections(text: str) -> list[Section]:
    found: dict[int, tuple[int, int, str, str]] = {}
    for m in _HEADING.finditer(text):
        number = m.group("kwnum") or m.group("num") or ""
        head = (m.group("head") or "").strip()
        # A numbered line is a heading when it starts with a short capitalised title phrase.
        if m.group("num") and not m.group("kw"):
            first = re.split(r"[.:]", head, maxsplit=1)[0]
            if len(first) > 70 or not first[:1].isupper():
                continue
            head = first
        found[m.start()] = (m.start(), m.end(), number, head.rstrip(".: "))
    for m in _INLINE_HEADING.finditer(text):
        if m.start() not in found:
            found[m.start()] = (m.start(), m.end(), m.group("kwnum"), (m.group("head") or "").strip().rstrip(".: "))
    # Table-of-contents entries read "Section 6.02 No Solicitation 58 Section 6.03 ...": a page number then the next entry.
    toc = re.compile(r"[ \t]\d{1,3}[ \t]+(?:Section|SECTION|ARTICLE|Article)\b")
    ordered = sorted(h for h in found.values() if not toc.search(text, h[0], min(len(text), h[0] + 160)))
    # Drop table-of-contents runs: three or more headings in a row each under 160 characters long.
    keep = [True] * len(ordered)
    for i in range(len(ordered)):
        window = ordered[i : i + 3]
        if len(window) == 3 and all(window[j + 1][0] - window[j][0] < 160 for j in range(2)):
            for j in range(i, i + 3):
                keep[j] = False
    ordered = [h for h, k in zip(ordered, keep) if k]
    sections: list[Section] = []
    for i, (s, e, number, head) in enumerate(ordered):
        end = ordered[i + 1][0] if i + 1 < len(ordered) else len(text)
        sections.append(Section(number=number, heading=head[:100], span=Span(s, end), heading_span=Span(s, e)))
    return sections


def _parties(text: str) -> list[Party]:
    pre = _PREAMBLE.search(text, 0, min(len(text), 60000))
    start = max(0, pre.start() - 200) if pre else 0
    out: dict[str, Party] = {}
    for m in _PARTY_ROLE.finditer(text, start, start + 4000):
        role = m.group("role").strip()
        name = re.sub(r"\s+", " ", m.group("name")).strip(" ,.")
        name = re.sub(r"^(?:by and (?:between|among)|between|among|and|by|of|with)\s+", "", name, flags=re.I).strip(" ,")
        if role.lower() in _NOT_PARTY or len(name) < 3:
            continue
        if role.lower() not in _ROLE_WORDS and not re.search(r"\b(?:Inc|Corp|LLC|Ltd|L\.P|LP|plc|S\.A|GmbH|N\.V|AG|Company|Corporation|Limited)\b", name):
            continue
        key = name.lower()
        if key not in out:
            out[key] = Party(name=name[:100], aliases=[role], span=Span(m.start("name"), m.end("name")))
        elif role not in out[key].aliases:
            out[key].aliases.append(role)
    return list(out.values())[:6]


_KIND = re.compile(
    r"\b((?:AMENDED AND RESTATED |FORM OF |MUTUAL |)(?:AGREEMENT AND PLAN OF (?:MERGER|REORGANIZATION)|"
    r"[A-Z][A-Za-z,&\- ]{0,60}?(?:AGREEMENT|Agreement|CONTRACT|Contract)))\b"
)
_AMONG = re.compile(r"(?i)\bby\s+and\s+(?:between|among)\b|\bbetween\b|\bamong\b")
_LIST_END = re.compile(r"(?i)\s(?:dated|date[d]?\s+as\s+of|effective|execution\s+version|table\s+of\s+contents|this\s+agreement|whereas|recitals)\b|\(|\n\s*\n")
_SUFFIX = re.compile(r"(?i)^(?:Inc|Inc\.|Corp|Corp\.|Corporation|LLC|L\.L\.C\.|Ltd|Ltd\.|Limited|L\.P\.|LP|plc|PLC|N\.V\.|S\.A\.|AG|GmbH|Co\.|Company|S\.p\.A\.)$")


def _list_parties(segment: str) -> list[str]:
    """Split 'A, Inc., B LLC and C Corp.' into party names, keeping corporate suffixes with their names."""
    parts = [p.strip(" ,;") for p in re.split(r",\s*|\s+and\s+|\s+AND\s+|\s{2,}", segment) if p.strip(" ,;")]
    names: list[str] = []
    for p in parts:
        if names and _SUFFIX.match(p):
            names[-1] = f"{names[-1]}, {p}"
        elif len(p) >= 3 and p[:1].isupper() and not p.lower().startswith(("a ", "an ", "the ")):
            names.append(p)
    return [re.sub(r"\s+", " ", n)[:100] for n in names][:6]


def cover_parties(text: str) -> list[tuple[str, int]]:
    """Names in the first 'by and between/among ...' list on the cover or in the preamble, with offsets."""
    for m in _AMONG.finditer(text, 0, min(len(text), 60000)):
        end = _LIST_END.search(text, m.end(), m.end() + 600)
        seg_end = end.start() if end else m.end() + 300
        segment = text[m.end():seg_end]
        names = _list_parties(segment)
        if len(names) >= 2:
            out = []
            for n in names:
                first = n.split(",")[0]
                pos = text.find(first, m.end(), seg_end)
                out.append((n, pos if pos >= 0 else m.end()))
            return out
    return []


def agreement_kind(text: str) -> str:
    m = _KIND.search(text[:20000])
    return re.sub(r"\s+", " ", m.group(1)).strip()[:80] if m else ""


def parse(text: str) -> Contract:
    title, title_span = _title(text)
    c = Contract(title=title, title_span=title_span)
    c.sections = _sections(text)
    c.parties = _parties(text)
    known = {p.name.lower() for p in c.parties}
    for name, pos in cover_parties(text):
        if not any(name.lower().split(",")[0] in k or k.split(",")[0] in name.lower() for k in known):
            c.parties.append(Party(name=name, aliases=[], span=Span(pos, pos + len(name.split(",")[0]))))
            known.add(name.lower())
    c.kind = agreement_kind(text)
    seen: set[str] = set()
    for rx in (_DEFINES, _INLINE_DEF):
        for m in rx.finditer(text):
            term = m.group("term").strip()
            if term in seen or len(term.split()) > 8:
                continue
            seen.add(term)
            c.definitions.append(Definition(term=term, span=_sentence_at(text, m.start()), section_index=_section_index(c.sections, m.start())))
    for m in _XREF.finditer(text):
        c.crossrefs.append(CrossRef(target=m.group("n"), span=_sentence_at(text, m.start()), section_index=_section_index(c.sections, m.start())))
    return c
