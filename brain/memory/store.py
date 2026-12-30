from __future__ import annotations

import hashlib
import math
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np

EMBED_DIM = 256
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _local_embed(text: str, dim: int = EMBED_DIM) -> np.ndarray:
    """Fast, deterministic local hashing embedding (unigrams + char trigrams).

    Works completely offline with zero heavy ML dependencies.
    """
    vec = np.zeros(dim, dtype=np.float32)
    if not text:
        return vec
    lowered = text.lower()
    tokens = _TOKEN_RE.findall(lowered)
    if not tokens:
        return vec

    for tok in tokens:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "little")
        idx = h % dim
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[idx] += sign * 2.0

        # Add character trigrams for partial/morphological matching
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                tri = tok[i : i + 3]
                th = int.from_bytes(hashlib.blake2b(tri.encode("utf-8"), digest_size=8).digest(), "little")
                t_idx = th % dim
                t_sign = 1.0 if ((th >> 16) & 1) == 0 else -1.0
                vec[t_idx] += t_sign * 0.4

    norm = float(np.linalg.norm(vec))
    if norm > 1e-8:
        vec /= norm
    return vec


def _vec_to_bytes(vec: np.ndarray) -> bytes:
    return vec.astype(np.float32).tobytes()


def _bytes_to_vec(blob: Optional[bytes]) -> Optional[np.ndarray]:
    if not blob:
        return None
    return np.frombuffer(blob, dtype=np.float32)


def _cosine(a: np.ndarray, b: Optional[np.ndarray]) -> float:
    if b is None or a.shape != b.shape:
        return 0.0
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-8:
        return 0.0
    return float(np.dot(a, b) / denom)


def _fts_query(raw: str) -> str:
    tokens = [t for t in _TOKEN_RE.findall(raw.lower()) if len(t) >= 2]
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"*' for t in tokens[:12])


class MemoryStore:
    """Persistent SQLite + FTS5 + vector cosine memory for VISION."""

    def __init__(
        self,
        db_path: Path,
        embed_fn: Optional[Callable[[str], np.ndarray]] = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._embed_fn = embed_fn or _local_embed
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    device TEXT NOT NULL DEFAULT 'unknown',
                    timestamp REAL NOT NULL,
                    embedding BLOB
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL DEFAULT 'general',
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    embedding BLOB,
                    UNIQUE(category, key)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS project_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_name TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'laptop',
                    file_path TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    embedding BLOB,
                    UNIQUE(project_name, file_path, chunk_index)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    due_at TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL
                )
                """
            )

            # FTS5 virtual tables for instant keyword recall
            cur.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts
                USING fts5(content, content='episodes', content_rowid='id')
                """
            )
            cur.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS project_chunks_fts
                USING fts5(project_name, file_path, content, content='project_chunks', content_rowid='id')
                """
            )

            # Keep FTS5 synchronized via triggers
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS episodes_ai AFTER INSERT ON episodes BEGIN
                    INSERT INTO episodes_fts(rowid, content) VALUES (new.id, new.content);
                END;
                """
            )
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS episodes_ad AFTER DELETE ON episodes BEGIN
                    INSERT INTO episodes_fts(episodes_fts, rowid, content) VALUES('delete', old.id, old.content);
                END;
                """
            )
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON project_chunks BEGIN
                    INSERT INTO project_chunks_fts(rowid, project_name, file_path, content)
                    VALUES (new.id, new.project_name, new.file_path, new.content);
                END;
                """
            )
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON project_chunks BEGIN
                    INSERT INTO project_chunks_fts(project_chunks_fts, rowid, project_name, file_path, content)
                    VALUES('delete', old.id, old.project_name, old.file_path, old.content);
                END;
                """
            )
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON project_chunks BEGIN
                    INSERT INTO project_chunks_fts(project_chunks_fts, rowid, project_name, file_path, content)
                    VALUES('delete', old.id, old.project_name, old.file_path, old.content);
                    INSERT INTO project_chunks_fts(rowid, project_name, file_path, content)
                    VALUES (new.id, new.project_name, new.file_path, new.content);
                END;
                """
            )
            self._conn.commit()

    def _embed(self, text: str) -> np.ndarray:
        try:
            vec = self._embed_fn(text)
            if isinstance(vec, np.ndarray) and vec.size > 0:
                return vec.astype(np.float32)
        except Exception:
            pass
        return _local_embed(text)

    # ---- Episodes ----
    def add_episode(self, role: str, content: str, device: str = "laptop") -> int:
        ts = time.time()
        emb = _vec_to_bytes(self._embed(content))
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO episodes (role, content, device, timestamp, embedding) VALUES (?, ?, ?, ?, ?)",
                (role, content, device, ts, emb),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def recent_episodes(self, limit: int = 12) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, role, content, device, timestamp FROM episodes ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    # ---- Facts ----
    def upsert_fact(self, category: str, key: str, value: str) -> int:
        ts = time.time()
        cat = category.strip().lower() or "general"
        k = key.strip()
        emb = _vec_to_bytes(self._embed(f"{cat} {k} {value}"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO facts (category, key, value, updated_at, embedding)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at,
                    embedding = excluded.embedding
                """,
                (cat, k, value.strip(), ts, emb),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT id FROM facts WHERE category = ? AND key = ?", (cat, k)
            ).fetchone()
            return int(row["id"])

    def list_facts(self, category: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            if category:
                rows = self._conn.execute(
                    "SELECT id, category, key, value, updated_at FROM facts WHERE category = ? ORDER BY updated_at DESC LIMIT ?",
                    (category.strip().lower(), limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, category, key, value, updated_at FROM facts ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    # ---- Project Chunks ----
    def index_project_file(
        self,
        project_name: str,
        file_path: str,
        chunks: List[str],
        source: str = "laptop",
    ) -> int:
        ts = time.time()
        inserted = 0
        with self._lock:
            # Remove old chunks for this exact file so deleted tail chunks don't linger
            self._conn.execute(
                "DELETE FROM project_chunks WHERE project_name = ? AND file_path = ?",
                (project_name, file_path),
            )
            for idx, chunk in enumerate(chunks):
                clean = chunk.strip()
                if not clean:
                    continue
                emb = _vec_to_bytes(self._embed(f"{project_name} {file_path} {clean}"))
                self._conn.execute(
                    """
                    INSERT INTO project_chunks (project_name, source, file_path, chunk_index, content, updated_at, embedding)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (project_name, source, file_path, idx, clean, ts, emb),
                )
                inserted += 1
            self._conn.commit()
        return inserted

    # ---- Hybrid Search ----
    def search_memory(self, query: str, top_k: int = 6) -> Dict[str, List[Dict[str, Any]]]:
        q_vec = self._embed(query)
        fts = _fts_query(query)
        results: Dict[str, List[Dict[str, Any]]] = {
            "facts": [],
            "projects": [],
            "episodes": [],
        }

        with self._lock:
            # 1. Facts (cosine + keyword boost)
            fact_rows = self._conn.execute(
                "SELECT id, category, key, value, updated_at, embedding FROM facts"
            ).fetchall()
            q_lower = query.lower()
            q_tokens = set(_TOKEN_RE.findall(q_lower))
            scored_facts = []
            for r in fact_rows:
                sim = _cosine(q_vec, _bytes_to_vec(r["embedding"]))
                text_l = f"{r['category']} {r['key']} {r['value']}".lower()
                kw_hits = sum(1 for t in q_tokens if t in text_l)
                score = sim + 0.25 * min(kw_hits, 4)
                if score > 0.12 or kw_hits > 0:
                    scored_facts.append((score, {
                        "id": r["id"],
                        "category": r["category"],
                        "key": r["key"],
                        "value": r["value"],
                        "score": round(score, 3),
                    }))
            scored_facts.sort(key=lambda x: x[0], reverse=True)
            results["facts"] = [x[1] for x in scored_facts[:top_k]]

            # 2. Project chunks (FTS5 candidate pool + cosine re-rank, fallback full scan if small)
            chunk_candidates: Dict[int, sqlite3.Row] = {}
            fts_ids: Dict[int, float] = {}
            if fts:
                try:
                    fts_rows = self._conn.execute(
                        """
                        SELECT pc.id, pc.project_name, pc.source, pc.file_path, pc.chunk_index,
                               pc.content, pc.embedding, bm25(project_chunks_fts) AS rank
                        FROM project_chunks_fts
                        JOIN project_chunks pc ON pc.id = project_chunks_fts.rowid
                        WHERE project_chunks_fts MATCH ?
                        ORDER BY rank
                        LIMIT 40
                        """,
                        (fts,),
                    ).fetchall()
                    for r in fts_rows:
                        chunk_candidates[r["id"]] = r
                        fts_ids[r["id"]] = max(0.0, 1.0 / (1.0 + math.fabs(float(r["rank"] or 0.0))))
                except sqlite3.OperationalError:
                    pass

            if len(chunk_candidates) < top_k * 2:
                extra_rows = self._conn.execute(
                    "SELECT id, project_name, source, file_path, chunk_index, content, embedding FROM project_chunks ORDER BY updated_at DESC LIMIT 200"
                ).fetchall()
                for r in extra_rows:
                    chunk_candidates.setdefault(r["id"], r)

            scored_chunks = []
            for cid, r in chunk_candidates.items():
                sim = _cosine(q_vec, _bytes_to_vec(r["embedding"]))
                fts_boost = fts_ids.get(cid, 0.0) * 0.55
                score = sim + fts_boost
                if score > 0.14 or cid in fts_ids:
                    scored_chunks.append((score, {
                        "id": r["id"],
                        "project_name": r["project_name"],
                        "source": r["source"],
                        "file_path": r["file_path"],
                        "chunk_index": r["chunk_index"],
                        "content": r["content"][:900],
                        "score": round(score, 3),
                    }))
            scored_chunks.sort(key=lambda x: x[0], reverse=True)
            results["projects"] = [x[1] for x in scored_chunks[:top_k]]

            # 3. Episodes
            ep_candidates: Dict[int, sqlite3.Row] = {}
            ep_fts_ids: Dict[int, float] = {}
            if fts:
                try:
                    fts_rows = self._conn.execute(
                        """
                        SELECT e.id, e.role, e.content, e.device, e.timestamp, e.embedding,
                               bm25(episodes_fts) AS rank
                        FROM episodes_fts
                        JOIN episodes e ON e.id = episodes_fts.rowid
                        WHERE episodes_fts MATCH ?
                        ORDER BY rank
                        LIMIT 30
                        """,
                        (fts,),
                    ).fetchall()
                    for r in fts_rows:
                        ep_candidates[r["id"]] = r
                        ep_fts_ids[r["id"]] = max(0.0, 1.0 / (1.0 + math.fabs(float(r["rank"] or 0.0))))
                except sqlite3.OperationalError:
                    pass

            if len(ep_candidates) < top_k:
                extra_rows = self._conn.execute(
                    "SELECT id, role, content, device, timestamp, embedding FROM episodes ORDER BY id DESC LIMIT 100"
                ).fetchall()
                for r in extra_rows:
                    ep_candidates.setdefault(r["id"], r)

            scored_eps = []
            for eid, r in ep_candidates.items():
                sim = _cosine(q_vec, _bytes_to_vec(r["embedding"]))
                fts_boost = ep_fts_ids.get(eid, 0.0) * 0.45
                score = sim + fts_boost
                if score > 0.16 or eid in ep_fts_ids:
                    scored_eps.append((score, {
                        "id": r["id"],
                        "role": r["role"],
                        "content": r["content"][:500],
                        "device": r["device"],
                        "timestamp": r["timestamp"],
                        "score": round(score, 3),
                    }))
            scored_eps.sort(key=lambda x: x[0], reverse=True)
            results["episodes"] = [x[1] for x in scored_eps[:top_k]]

        return results

    def search_projects(self, query: str, top_k: int = 8) -> List[Dict[str, Any]]:
        return self.search_memory(query, top_k=top_k)["projects"]

    # ---- Reminders ----
    def add_reminder(self, text: str, due_at: Optional[str] = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reminders (text, due_at, status, created_at) VALUES (?, ?, 'pending', ?)",
                (text.strip(), due_at, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_reminders(self, status: Optional[str] = "pending", limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT id, text, due_at, status, created_at FROM reminders WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, text, due_at, status, created_at FROM reminders ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def complete_reminder(self, reminder_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reminders SET status = 'done' WHERE id = ?",
                (reminder_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            episodes = self._conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
            facts = self._conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            chunks = self._conn.execute("SELECT COUNT(*) FROM project_chunks").fetchone()[0]
            reminders = self._conn.execute(
                "SELECT COUNT(*) FROM reminders WHERE status = 'pending'"
            ).fetchone()[0]
        size_mb = round(self.db_path.stat().st_size / (1024 * 1024), 3) if self.db_path.exists() else 0.0
        return {
            "episodes": int(episodes),
            "facts": int(facts),
            "project_chunks": int(chunks),
            "pending_reminders": int(reminders),
            "db_size_mb": size_mb,
            "db_path": str(self.db_path),
        }

    def checkpoint(self) -> None:
        """Flush SQLite WAL frames into the main DB file before cloud backup."""
        with self._lock:
            self._conn.commit()
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.OperationalError:
                pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()
