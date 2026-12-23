from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class KnowledgeStore:
    """Durable source-of-truth store. SAG2's FTS index is rebuilt from this store."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS knowledge (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                text TEXT NOT NULL,
                source TEXT,
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        self.db.execute("CREATE INDEX IF NOT EXISTS knowledge_updated ON knowledge(updated_at)")
        self.db.execute("CREATE INDEX IF NOT EXISTS knowledge_source ON knowledge(source)")
        self.db.commit()

    def create(self, item_id: str, title: str, content: str, source: str | None,
               metadata: dict[str, Any]) -> dict:
        now = utc_now()
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO knowledge(id,title,text,source,metadata,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (item_id, title, content, source, json.dumps(metadata, ensure_ascii=False), now, now),
            )
        return self.get(item_id)

    def update(self, item_id: str, fields: dict[str, Any]) -> dict | None:
        current = self.get(item_id)
        if current is None:
            return None
        values = {
            "title": fields.get("title", current["title"]),
            "text": fields.get("text", current["text"]),
            "source": fields.get("source", current["source"]),
            "metadata": fields.get("metadata", current["metadata"]),
        }
        with self.lock, self.db:
            self.db.execute(
                "UPDATE knowledge SET title=?,text=?,source=?,metadata=?,updated_at=? WHERE id=?",
                (values["title"], values["text"], values["source"],
                 json.dumps(values["metadata"], ensure_ascii=False), utc_now(), item_id),
            )
        return self.get(item_id)

    def delete(self, item_id: str) -> bool:
        with self.lock, self.db:
            cur = self.db.execute("DELETE FROM knowledge WHERE id=?", (item_id,))
            return cur.rowcount > 0

    def delete_by_source(self, source: str) -> list[dict]:
        """Delete and return every knowledge record whose source exactly matches."""
        with self.lock, self.db:
            rows = self.db.execute(
                "SELECT * FROM knowledge WHERE source=? ORDER BY id", (source,)
            ).fetchall()
            if rows:
                self.db.execute("DELETE FROM knowledge WHERE source=?", (source,))
        return [self._decode(row) for row in rows]

    def get(self, item_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM knowledge WHERE id=?", (item_id,)).fetchone()
        return self._decode(row) if row else None

    def list(self, offset: int, limit: int) -> tuple[list[dict], int]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM knowledge ORDER BY updated_at DESC LIMIT ? OFFSET ?", (limit, offset)
            ).fetchall()
            total = self.db.execute("SELECT COUNT(*) FROM knowledge").fetchone()[0]
        return [self._decode(row) for row in rows], total

    def all_for_index(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM knowledge ORDER BY id").fetchall()
        return [self._decode(row) for row in rows]

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "title": row["title"], "text": row["text"],
            "source": row["source"], "metadata": json.loads(row["metadata"]),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    def restore(self, item: dict) -> None:
        """Restore a previously read record after an index rebuild failure."""
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO knowledge(id,title,text,source,metadata,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (item["id"], item["title"], item["text"], item["source"],
                 json.dumps(item["metadata"], ensure_ascii=False),
                 item["created_at"], item["updated_at"]),
            )

    def close(self) -> None:
        with self.lock:
            self.db.close()
