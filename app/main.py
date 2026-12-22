from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from engine import Sag2Engine
from storage import KnowledgeStore


DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))


class KnowledgeInput(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1)
    source: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    text: str | None = Field(default=None, min_length=1)
    source: str | None = None
    metadata: dict[str, Any] | None = None


class BatchInput(BaseModel):
    items: list[KnowledgeInput] = Field(min_length=1, max_length=500)


class SearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=10000)
    candidate_k: int = Field(default=100, ge=1, le=500)
    seed_k: int = Field(default=10, ge=1, le=50)
    max_hops: int = Field(default=2, ge=0, le=2)
    expansion_term_limit: int = Field(default=20, ge=1, le=100)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = KnowledgeStore(DATA_DIR / "knowledge.sqlite")
    engine = Sag2Engine(DATA_DIR)
    engine.load_model()
    docs = store.all_for_index()
    await engine.rebuild(docs)
    app.state.store = store
    app.state.engine = engine
    yield
    engine.close()
    store.close()


app = FastAPI(
    title="SAG2 Knowledge Service",
    version="1.0.0",
    description="Persistent CRUD and multi-hop evidence retrieval API backed by SAG2 and local Qwen3 reranking.",
    lifespan=lifespan,
)


async def verify_api_key(x_api_key: str | None = Header(default=None)):
    expected = os.getenv("API_KEY", "")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


@app.get("/api/v1/health")
async def health(request: Request):
    engine: Sag2Engine = request.app.state.engine
    return {
        "status": "ok" if engine.ready else "starting",
        "model_loaded": engine.reranker is not None,
        "index_loaded": engine.index is not None,
    }


@app.post("/api/v1/knowledge", status_code=201, dependencies=[])
async def create_knowledge(payload: KnowledgeInput, request: Request,
                           _: None = __import__("fastapi").Depends(verify_api_key)):
    store: KnowledgeStore = request.app.state.store
    engine: Sag2Engine = request.app.state.engine
    item_id = str(uuid.uuid4())
    item = store.create(item_id, payload.title, payload.text, payload.source, payload.metadata)
    try:
        await engine.rebuild(store.all_for_index())
    except Exception:
        store.delete(item_id)
        raise HTTPException(status_code=500, detail="Index rebuild failed; knowledge write rolled back")
    return item


@app.post("/api/v1/knowledge/batch", status_code=201)
async def batch_create(payload: BatchInput, request: Request,
                       _: None = __import__("fastapi").Depends(verify_api_key)):
    store: KnowledgeStore = request.app.state.store
    engine: Sag2Engine = request.app.state.engine
    created = []
    try:
        for item in payload.items:
            created.append(store.create(
                str(uuid.uuid4()), item.title, item.text, item.source, item.metadata
            ))
        await engine.rebuild(store.all_for_index())
    except Exception:
        for item in created:
            store.delete(item["id"])
        raise HTTPException(status_code=500, detail="Batch indexing failed; batch rolled back")
    return {"count": len(created), "items": created}


@app.get("/api/v1/knowledge")
async def list_knowledge(request: Request, offset: int = Query(0, ge=0),
                         limit: int = Query(20, ge=1, le=200),
                         _: None = __import__("fastapi").Depends(verify_api_key)):
    items, total = request.app.state.store.list(offset, limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@app.get("/api/v1/knowledge/{knowledge_id}")
async def get_knowledge(knowledge_id: str, request: Request,
                        _: None = __import__("fastapi").Depends(verify_api_key)):
    item = request.app.state.store.get(knowledge_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Knowledge not found")
    return item


@app.put("/api/v1/knowledge/{knowledge_id}")
async def update_knowledge(knowledge_id: str, payload: KnowledgeUpdate, request: Request,
                           _: None = __import__("fastapi").Depends(verify_api_key)):
    store: KnowledgeStore = request.app.state.store
    engine: Sag2Engine = request.app.state.engine
    fields = payload.model_dump(exclude_unset=True)
    item = store.update(knowledge_id, fields)
    if item is None:
        raise HTTPException(status_code=404, detail="Knowledge not found")
    try:
        await engine.rebuild(store.all_for_index())
    except Exception:
        raise HTTPException(status_code=500, detail="Index rebuild failed; retry after service restart")
    return item


@app.delete("/api/v1/knowledge/{knowledge_id}", status_code=204)
async def delete_knowledge(knowledge_id: str, request: Request,
                           _: None = __import__("fastapi").Depends(verify_api_key)):
    store: KnowledgeStore = request.app.state.store
    engine: Sag2Engine = request.app.state.engine
    if not store.delete(knowledge_id):
        raise HTTPException(status_code=404, detail="Knowledge not found")
    try:
        await engine.rebuild(store.all_for_index())
    except Exception:
        raise HTTPException(status_code=500, detail="Index rebuild failed; retry after service restart")
    return Response(status_code=204)


@app.post("/api/v1/search")
async def search(payload: SearchInput, request: Request,
                 _: None = __import__("fastapi").Depends(verify_api_key)):
    docs = request.app.state.store.all_for_index()
    try:
        return await request.app.state.engine.search(
            payload.query, docs, payload.candidate_k, payload.seed_k,
            payload.max_hops, payload.expansion_term_limit,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"SAG2 search failed: {exc}") from exc
