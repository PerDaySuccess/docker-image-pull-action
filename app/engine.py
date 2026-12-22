from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

# The official SAG2 scripts are copied into /opt/sag2/scripts in the image.
import sys
sys.path.insert(0, "/opt/sag2/scripts")

from sag2 import CorpusIndex, DEFAULT_CHUNK_CHARS, search_sag2
from local_reranker import LocalReranker, LocalScorer


class Sag2Engine:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = data_dir / "sag2.sqlite"
        self.rerank_cache = data_dir / "rerank-cache"
        self.rerank_cache.mkdir(parents=True, exist_ok=True)
        self.index: CorpusIndex | None = None
        self.reranker: LocalReranker | None = None
        self.scorer: LocalScorer | None = None
        self.lock = asyncio.Lock()
        self.ready = False

    def load_model(self) -> None:
        model_path = Path(os.getenv("RERANKER_MODEL_PATH", "/opt/models/qwen3-reranker-0.6b"))
        device = os.getenv("RERANKER_DEVICE", "auto")
        batch_size = int(os.getenv("RERANKER_BATCH_SIZE", "4"))
        self.reranker = LocalReranker(
            path=model_path, model="qwen", backend="transformers",
            device=device, batch_size=batch_size,
        )
        self.scorer = LocalScorer(self.reranker, self.rerank_cache, protocol="sag2")

    def _build_index(self, documents: list[dict]) -> CorpusIndex:
        corpus = [
            {"idx": f"{doc['id']}_0", "title": doc["title"], "text": doc["text"]}
            for doc in documents
        ]
        canonical = json.dumps(corpus, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        # Build into a separate database; only publish it after a successful build.
        temp_path = self.data_dir / "sag2.building.sqlite"
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(temp_path) + suffix)
            if candidate.exists():
                candidate.unlink()
        index = CorpusIndex(temp_path, corpus, fingerprint, DEFAULT_CHUNK_CHARS)
        index.close()
        for suffix in ("-wal", "-shm"):
            candidate = Path(str(temp_path) + suffix)
            if candidate.exists():
                candidate.unlink()
        if self.index is not None:
            self.index.close()
            self.index = None
        os.replace(temp_path, self.index_path)
        # Load the published index using the same corpus/signature.
        return CorpusIndex(self.index_path, corpus, fingerprint, DEFAULT_CHUNK_CHARS)

    async def rebuild(self, documents: list[dict]) -> None:
        async with self.lock:
            # CorpusIndex owns a sqlite3 connection with SQLite's default
            # check_same_thread=True. Build it on the event-loop thread because
            # search_sag2 also accesses that connection on this thread.
            self.index = self._build_index(documents)
            self.ready = True

    async def search(self, query: str, documents: list[dict], candidate_k: int = 100,
                     seed_k: int = 10, max_hops: int = 2,
                     expansion_term_limit: int = 20) -> dict[str, Any]:
        async with self.lock:
            if self.index is None or self.scorer is None:
                raise RuntimeError("SAG2 engine is not ready")
            result = await search_sag2(
                self.index, self.scorer, query,
                candidate_k=candidate_k, seed_k=seed_k,
                max_hops=max_hops, expansion_term_limit=expansion_term_limit,
            )
            by_id = {doc["id"]: doc for doc in documents}
            rows = []
            for candidate in result["candidates"]:
                source_id = candidate.get("source_id")
                source = by_id.get(source_id, {})
                rows.append({
                    "knowledge_id": source_id,
                    "title": candidate.get("title") or source.get("title"),
                    "content": candidate.get("content"),
                    "heading": candidate.get("heading"),
                    "score": candidate.get("jev_score"),
                    "hop": candidate.get("hop"),
                    "source": source.get("source"),
                    "metadata": source.get("metadata", {}),
                })
            return {
                "query": query, "algorithm": "SAG2",
                "reranker": self.reranker.config if self.reranker else None,
                "elapsed_ms": result["elapsed_ms"],
                "results": rows,
                "trace": result["trace"],
            }

    def close(self) -> None:
        if self.index is not None:
            self.index.close()
            self.index = None
        self.ready = False
