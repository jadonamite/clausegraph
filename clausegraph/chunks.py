"""The paper's RCTS chunking (500 characters, no overlap), with each chunk's exact character span.

Settings match bench/legalbenchrag/methods/baseline.py, so the vector baseline and ClauseGraph score
the same chunks with the same vectors.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter

from . import nim

ROOT = Path(__file__).resolve().parents[1]
CHUNK = 500

_SPLITTER = RecursiveCharacterTextSplitter(
    separators=["\n\n", "\n", "!", "?", ".", ":", ";", ",", " ", ""],
    chunk_size=CHUNK, chunk_overlap=0, length_function=len, is_separator_regex=False, strip_whitespace=False,
)


@dataclass
class Chunks:
    source_id: str
    spans: list[tuple[int, int]]
    texts: list[str]
    vectors: np.ndarray | None = None   # (n, dim) unit vectors, float16


def read(source_id: str) -> str:
    return (ROOT / "data/corpus" / source_id).read_text()


@lru_cache(maxsize=4096)
def split(source_id: str) -> Chunks:
    text = read(source_id)
    parts = _SPLITTER.split_text(text)
    assert "".join(parts) == text
    spans, pos = [], 0
    for p in parts:
        spans.append((pos, pos + len(p)))
        pos += len(p)
    return Chunks(source_id, spans, parts)


async def with_vectors(source_ids: list[str], progress: bool = False) -> dict[str, Chunks]:
    """Chunks and passage vectors for each document; one batched pass over whatever is not cached."""
    docs = {s: split(s) for s in source_ids}
    texts = [t for c in docs.values() for t in c.texts]
    vecs = await nim.embed(texts, "passage", progress=progress)
    i = 0
    for c in docs.values():
        c.vectors = vecs[i : i + len(c.texts)].astype(np.float16)
        i += len(c.texts)
    return docs
