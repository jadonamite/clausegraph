"""HTTP API and the web page.

    uvicorn clausegraph.api:app --port 8000 --workers 1

One worker: the NIM rate limiter and the embedding cache are per process.

POST /ask {"question": ..., "as_of": "YYYY-MM-DD" | null}   answer, clause cards, citation check, or a refusal
GET  /clause/{id}?as_of=                                     one section: wording in force, versions, links, graph
GET  /versions/{section_id}                                  every wording a section has had
GET  /contracts                                              the library
GET  /health                                                 store reachable, contract count
GET  /                                                       the web page
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator
from selfgraph import neighbors_mermaid

from . import library, qa

WEB = Path(__file__).resolve().parent / "web"
OUT = Path(__file__).resolve().parents[1] / "frontend" / "out"
STATE: dict = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    logging.getLogger("selfgraph").setLevel(logging.ERROR)
    g = library.open_library(qa.NAMESPACE, embeddings=False)
    catalog = library.open_library(qa.NAMESPACE + "-catalog", embeddings=False)
    async with g, catalog:
        STATE["g"], STATE["catalog"] = g, catalog
        await qa.index(g)
        yield
    STATE.clear()


app = FastAPI(title="ClauseGraph", lifespan=lifespan)
# The web app may be hosted on another origin (CLAUSEGRAPH_ORIGINS, comma separated) and call this API.
if origins := [o.strip() for o in os.environ.get("CLAUSEGRAPH_ORIGINS", "").split(",") if o.strip()]:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["content-type"])


def _date(v: str | None) -> str | None:
    if not v:
        return None
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise HTTPException(422, f"as_of must be YYYY-MM-DD, got {v!r}") from None


class AskIn(BaseModel):
    question: str
    as_of: str | None = None

    @field_validator("question")
    @classmethod
    def _q(cls, v: str) -> str:
        v = v.strip()
        if not v or len(v) > 2000:
            raise ValueError("question must be 1-2000 characters")
        return v


@app.post("/ask")
async def ask(body: AskIn) -> dict:
    return await qa.ask(body.question, as_of=_date(body.as_of), g=STATE["g"], catalog=STATE["catalog"])


@app.get("/clause/{entity_id:path}")
async def clause(entity_id: str, as_of: str | None = None) -> dict:
    g, as_of = STATE["g"], _date(as_of)
    ent = await g.entities.get(entity_id)
    if ent is None:
        raise HTTPException(404, f"no entity {entity_id}")
    p = ent.properties or {}
    docs = await qa.index(g)
    nb_in = await g.neighbors(entity_id, direction="in", types=["HAS_SECTION", "DEFINES"], limit=5)
    owner = next((docs[n.entity.id] for n in nb_in.neighbors if n.entity.id in docs), None)
    if owner is None:
        # A defined term hangs off a section; walk one more hop to its agreement.
        for n in nb_in.neighbors:
            up = await g.neighbors(n.entity.id, direction="in", types=["HAS_SECTION"], limit=2)
            owner = next((docs[u.entity.id] for u in up.neighbors if u.entity.id in docs), None)
            if owner:
                break
    source = p.get("source_id") or (owner.source_id if owner else None)
    out = {"id": ent.id, "type": ent.type, "name": ent.name, "contract": owner.name if owner else None,
           "source_id": source, "start": p.get("start"), "end": p.get("end"), "status": "original",
           "text": qa.read(source)[int(p["start"]):int(p["end"])] if source and "start" in p else ""}
    if ent.type == "Section":
        w = await qa._wording(g, entity_id, as_of)
        wp = (w.properties or {}) if w else {}
        if w is not None and wp.get("kind") not in (None, "original"):
            out.update(status="added" if p.get("added") else "amended", source_id=wp["source_id"],
                       start=wp["start"], end=wp["end"], wording=w.name,
                       text=qa.read(wp["source_id"])[int(wp["start"]):int(wp["end"])])
        out["versions"] = await qa.versions(g, entity_id)
        out["links"] = await qa.links(g, entity_id, p.get("source_id") or (owner.source_id if owner else source))
    walk = await g.neighbors(entity_id, direction="both", limit=40, as_of=as_of,
                             types=["HAS_SECTION", "HAS_WORDING", "USES", "REFERS_TO", "DEFINES", "AMENDED_BY"])
    out["mermaid"] = neighbors_mermaid(walk)
    return out


@app.get("/versions/{section_id:path}")
async def versions(section_id: str) -> dict:
    return {"section_id": section_id, "versions": await qa.versions(STATE["g"], section_id)}


@app.get("/contracts")
async def contracts() -> list[dict]:
    docs = await qa.index(STATE["g"])
    return sorted(({"agreement_id": d.agreement_id, "name": d.name, "dated": d.dated, "source_id": d.source_id,
                    "amendments": [{"agreement_id": a[0], "effective": a[2]} for a in d.amendments]}
                   for d in docs.values() if not d.amendment), key=lambda d: d["name"].lower())


@app.get("/health")
async def health() -> dict:
    docs = await qa.index(STATE["g"])
    return {"ok": True, "namespace": qa.NAMESPACE, "contracts": sum(not d.amendment for d in docs.values()),
            "amendments": sum(d.amendment for d in docs.values())}


# The web app: frontend/ (Next.js, static export) built into frontend/out; without a build, the plain page.
if (OUT / "index.html").exists():
    app.mount("/", StaticFiles(directory=OUT, html=True), name="web")
else:
    @app.get("/")
    async def page() -> FileResponse:
        return FileResponse(WEB / "index.html")
