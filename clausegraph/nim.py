"""Models on NVIDIA NIM (build.nvidia.com): embeddings and answers, with Groq as an answer fallback.

One process-wide limiter keeps every NIM call under the account's request rate (about 40 a minute).
Embeddings are cached on disk by model, input type and text, so a corpus is embedded once and the
vector baseline and ClauseGraph read the same vectors. Keys come from .env and are never logged.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import time
from collections import deque
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
NIM_URL = "https://integrate.api.nvidia.com/v1"
GROQ_URL = "https://api.groq.com/openai/v1"
EMBED_MODEL = os.environ.get("CLAUSEGRAPH_EMBED_MODEL", "nvidia/nemotron-3.5-embed-8b")
ANSWER_MODEL = os.environ.get("CLAUSEGRAPH_ANSWER_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
GROQ_MODEL = os.environ.get("CLAUSEGRAPH_GROQ_MODEL", "llama-3.3-70b-versatile")
EMBED_BATCH = 128


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines from .env into the environment, without overriding what is already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


load_env()


class RateLimiter:
    """At most `rate` calls in any `per`-second window, across every task in the process."""

    def __init__(self, rate: int = int(os.environ.get("NIM_RPM", "35")), per: float = 60.0):
        self.rate, self.per = rate, per
        self.calls: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                while self.calls and now - self.calls[0] >= self.per:
                    self.calls.popleft()
                if len(self.calls) < self.rate:
                    self.calls.append(now)
                    return
                await asyncio.sleep(self.per - (now - self.calls[0]) + 0.05)


NIM_LIMIT = RateLimiter()


def _key(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise RuntimeError(f"{name} is not set; add it to .env")
    return value


async def _post(url: str, key: str, body: dict, limiter: RateLimiter | None, tries: int = 5) -> dict:
    """POST with retries on rate limits and server errors. Errors never include the key."""
    delay = 4.0
    for attempt in range(1, tries + 1):
        if limiter is not None:
            await limiter.wait()
        try:
            async with httpx.AsyncClient(timeout=180) as client:
                r = await client.post(url, json=body, headers={"Authorization": f"Bearer {key}"})
        except httpx.TransportError as exc:
            if attempt == tries:
                raise RuntimeError(f"{url}: {type(exc).__name__}") from None
        else:
            if r.status_code == 200:
                return r.json()
            if r.status_code not in (429, 500, 502, 503, 504) or attempt == tries:
                raise RuntimeError(f"{url}: HTTP {r.status_code} {r.text[:200]}")
            retry_after = r.headers.get("retry-after")
            delay = max(delay, float(retry_after)) if retry_after and retry_after.isdigit() else delay
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)
    raise AssertionError("unreachable")


class EmbedCache:
    """Vectors on disk, float16, keyed by sha256(model, input type, text)."""

    def __init__(self, path: Path = ROOT / ".cache/embeddings.sqlite"):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=60)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS v (k TEXT PRIMARY KEY, dim INTEGER, vec BLOB)")
        self.db.execute("CREATE TABLE IF NOT EXISTS rejected (k TEXT PRIMARY KEY, model TEXT, input_type TEXT, text TEXT)")

    @staticmethod
    def key(model: str, input_type: str, text: str) -> str:
        return hashlib.sha256(f"{model}\x00{input_type}\x00{text}".encode()).hexdigest()

    def get_many(self, keys: list[str]) -> dict[str, np.ndarray]:
        out: dict[str, np.ndarray] = {}
        for i in range(0, len(keys), 900):
            part = keys[i : i + 900]
            q = f"SELECT k, vec FROM v WHERE k IN ({','.join('?' * len(part))})"
            for k, blob in self.db.execute(q, part):
                out[k] = np.frombuffer(blob, dtype=np.float16)
        return out

    def reject(self, k: str, model: str, input_type: str, text: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO rejected VALUES (?, ?, ?, ?)", (k, model, input_type, text))
        self.db.commit()

    def put_many(self, rows: list[tuple[str, np.ndarray]]) -> None:
        self.db.executemany("INSERT OR REPLACE INTO v VALUES (?, ?, ?)",
                            [(k, len(v), v.astype(np.float16).tobytes()) for k, v in rows])
        self.db.commit()


_CACHE: EmbedCache | None = None


def cache() -> EmbedCache:
    global _CACHE
    if _CACHE is None:
        _CACHE = EmbedCache()
    return _CACHE


async def embed(texts: list[str], input_type: str = "passage", model: str = EMBED_MODEL,
                progress: bool = False) -> np.ndarray:
    """Unit-normalised float32 vectors, one per text, in order. Cached texts cost no call."""
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    c = cache()
    keys = [EmbedCache.key(model, input_type, t) for t in texts]
    have = c.get_many(sorted(set(keys)))
    pending = {k: t for k, t in zip(keys, texts) if k not in have}
    # NIM's content screening rejects a few non-legal fragments (bare SEC page-footer URLs); keep
    # those in their own batches so ordinary batches go through in one call.
    todo = sorted(pending.items(), key=lambda kt: ("http" in kt[1], kt[0]))
    done = 0
    for i in range(0, len(todo), EMBED_BATCH):
        part = todo[i : i + EMBED_BATCH]
        rows = await _embed_part(model, input_type, part)
        c.put_many(rows)
        have.update((k, v.astype(np.float16)) for k, v in rows)
        done += len(part)
        if progress:
            print(f"  embedded {done}/{len(todo)}", flush=True)
    return np.stack([have[k].astype(np.float32) for k in keys])


async def _embed_part(model: str, input_type: str, part: list[tuple[str, str]]) -> list[tuple[str, np.ndarray]]:
    """Embed one batch; when NIM's content screening rejects it, bisect. A single rejected text gets a
    zero vector (it can never be retrieved, by any method reading this cache) and is recorded."""
    blank = [(k, t) for k, t in part if not t.strip()]
    if blank:
        # Whitespace-only chunks carry nothing to retrieve, and NIM rejects them: zero vectors, no call.
        rest = [(k, t) for k, t in part if t.strip()]
        zeros = [(k, np.zeros(_dim(model), dtype=np.float32)) for k, _ in blank]
        return zeros + (await _embed_part(model, input_type, rest) if rest else [])
    body = {"model": model, "input": [t for _, t in part],
            "input_type": input_type, "encoding_format": "float", "truncate": "END"}
    try:
        data = await _post(f"{NIM_URL}/embeddings", _key("NVIDIA_API_KEY"), body, NIM_LIMIT)
    except RuntimeError as exc:
        if "HTTP 422" not in str(exc) or "content safety" not in str(exc):
            raise
        if len(part) == 1:
            k, t = part[0]
            cache().reject(k, model, input_type, t)
            return [(k, np.zeros(_dim(model), dtype=np.float32))]
        h = len(part) // 2
        return await _embed_part(model, input_type, part[:h]) + await _embed_part(model, input_type, part[h:])
    vecs = [np.asarray(d["embedding"], dtype=np.float32) for d in sorted(data["data"], key=lambda d: d["index"])]
    return [(k, v / (np.linalg.norm(v) or 1.0)) for (k, _), v in zip(part, vecs)]


_DIMS: dict[str, int] = {}


def _dim(model: str) -> int:
    if model not in _DIMS:
        row = cache().db.execute("SELECT dim FROM v WHERE dim > 0 LIMIT 1").fetchone()
        _DIMS[model] = row[0] if row else 4096
    return _DIMS[model]


class NimEmbedder:
    """SelfGraph's Embedder protocol over NIM. Queries and passages embed differently on NIM's
    asymmetric models, so a graph that embeds stored text uses input_type="passage"."""

    def __init__(self, input_type: str = "passage", model: str = EMBED_MODEL):
        self.input_type, self.model = input_type, model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return (await embed(texts, self.input_type, self.model)).tolist()


async def chat(system: str, user: str, *, max_tokens: int = 1200, temperature: float = 0.0,
               think: bool = False) -> tuple[str, str]:
    """Answer with the NIM model, falling back to Groq when its key is set. Returns (text, model).

    The NIM model reasons before it answers, and its reasoning counts against max_tokens: with think off
    it answers directly. A reply cut off before any content is retried once with four times the budget."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    errors = []
    try:
        nim_body = {**body, "model": ANSWER_MODEL, "chat_template_kwargs": {"enable_thinking": think}}
        for _ in range(2):
            data = await _post(f"{NIM_URL}/chat/completions", _key("NVIDIA_API_KEY"), nim_body, NIM_LIMIT, tries=3)
            text = (data["choices"][0]["message"].get("content") or "").strip()
            if text:
                return text, ANSWER_MODEL
            nim_body["max_tokens"] *= 4
        errors.append("NIM returned no answer text")
    except RuntimeError as exc:
        errors.append(str(exc))
    if os.environ.get("GROQ_API_KEY"):
        data = await _post(f"{GROQ_URL}/chat/completions", _key("GROQ_API_KEY"), {**body, "model": GROQ_MODEL}, None, tries=3)
        return (data["choices"][0]["message"].get("content") or "").strip(), GROQ_MODEL
    raise RuntimeError("answer model unavailable: " + "; ".join(errors))


def parse_json(text: str) -> dict:
    """The first JSON object in a model reply, tolerating code fences."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start : end + 1])
