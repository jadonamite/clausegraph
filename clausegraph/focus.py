"""Cut long retrieved spans down to the sentences that answer the question.

A graph hit can be a whole section or a 2,000-character chunk. Within it, pick the contiguous run
of sentences (up to `width` characters) sharing the most question words, weighted by how rare each
word is in the document. Lexical and model-free.
"""

from __future__ import annotations

import math
import re
from collections import Counter

_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("""a an the of to in on for by with and or not no is are was were be been being this that these those
it its as at from any all such which who whom whose than then there their them they he she his her we our you your
does do did doc document documents contract agreement consider between parties party shall may must will would
can could should under upon into out about other each if provide provides provided mention mentions information
what are there whether""".split())
_SENT = re.compile(r"[^.;:\n]+(?:[.;:\n]+|$)")


def question_part(query: str) -> str:
    """Drop the 'Consider the X Agreement between A and B;' preamble: it names the document, not the clause."""
    return query.split(";", 1)[1] if ";" in query else query


def terms(s: str) -> list[str]:
    return [w for w in _WORD.findall(s.lower()) if w not in _STOP and len(w) > 2]


def _stem(w: str) -> str:
    for suf in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


class Focus:
    def __init__(self, doc_text: str):
        self.text = doc_text
        sents = [m.group() for m in _SENT.finditer(doc_text)]
        df = Counter()
        for s in sents:
            df.update({_stem(w) for w in terms(s)})
        self.n = max(1, len(sents))
        self.df = df

    def idf(self, w: str) -> float:
        return math.log(1 + self.n / (1 + self.df.get(w, 0)))

    def best_window(self, start: int, end: int, query_terms: set[str], width: int) -> tuple[int, int, float]:
        if end - start <= width:
            return start, end, self._score(self.text[start:end], query_terms)
        sents = [(start + m.start(), start + m.end()) for m in _SENT.finditer(self.text[start:end]) if m.group().strip()]
        best = (start, min(end, start + width), -1.0)
        for i in range(len(sents)):
            j, s0 = i, sents[i][0]
            while j + 1 < len(sents) and sents[j + 1][1] - s0 <= width:
                j += 1
            e0 = min(sents[j][1], s0 + width)
            sc = self._score(self.text[s0:e0], query_terms)
            if sc > best[2]:
                best = (s0, e0, sc)
        return best

    def top_windows(self, query_terms: set[str], width: int, n: int) -> list[tuple[int, int, float]]:
        """The n best non-overlapping windows anywhere in the document, best first."""
        sents = [(m.start(), m.end()) for m in _SENT.finditer(self.text) if m.group().strip()]
        cands = []
        for i in range(len(sents)):
            j, s0 = i, sents[i][0]
            while j + 1 < len(sents) and sents[j + 1][1] - s0 <= width:
                j += 1
            e0 = min(sents[j][1], s0 + width)
            cands.append((self._score(self.text[s0:e0], query_terms), s0, e0))
        cands.sort(key=lambda c: -c[0])
        picked: list[tuple[int, int, float]] = []
        for sc, s0, e0 in cands:
            if sc <= 0 or len(picked) == n:
                break
            if all(e0 <= ps or s0 >= pe for ps, pe, _ in picked):
                picked.append((s0, e0, sc))
        return picked

    def _score(self, s: str, query_terms: set[str]) -> float:
        present = {_stem(w) for w in terms(s)}
        return sum(self.idf(w) for w in query_terms if w in present)


def focus(query: str, spans: list[tuple[str, int, int]], read, width: int = 600, top: int = 10) -> list[tuple[str, int, int]]:
    """Return, best first: the focused window of each of the first `top` spans (re-ranked by score),
    then the rest of the original spans in their original order. `read(source_id)` gives the text."""
    q = {_stem(w) for w in terms(question_part(query))}
    cache: dict[str, Focus] = {}
    windows = []
    for rank, (f, s, e) in enumerate(spans[:top]):
        if f not in cache:
            cache[f] = Focus(read(f))
        ws, we, sc = cache[f].best_window(s, e, q, width)
        windows.append((sc, -rank, (f, ws, we)))
    windows.sort(reverse=True)
    return [w for _, _, w in windows] + list(spans)
