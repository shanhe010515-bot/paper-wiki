from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import time
from pathlib import Path
from typing import Any


class PaperStore:
    """Zero-ops SQLite persistence for deduplication, user preference weights, jobs, and vector index."""

    def __init__(self, vault_path: Path) -> None:
        self.vault_path = vault_path
        self.db_path = vault_path / ".paper_wiki.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS paper_interactions (
                    paper_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    domain_tag TEXT DEFAULT '',
                    organization TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS domain_weights (
                    domain_tag TEXT PRIMARY KEY,
                    score REAL NOT NULL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS reading_jobs (
                    job_id TEXT PRIMARY KEY,
                    paper_id TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    stage TEXT DEFAULT '',
                    progress INTEGER DEFAULT 0,
                    error TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS paper_embeddings (
                    paper_id TEXT PRIMARY KEY,
                    note_stem TEXT NOT NULL,
                    title TEXT NOT NULL,
                    topic TEXT DEFAULT '',
                    summary_text TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    date_read TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS saved_papers (
                    paper_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    title_zh TEXT DEFAULT '',
                    domain_tag TEXT DEFAULT '',
                    ccf_rank TEXT DEFAULT '',
                    organization TEXT DEFAULT '',
                    authors_json TEXT DEFAULT '[]',
                    highlight TEXT DEFAULT '',
                    pdf_url TEXT DEFAULT '',
                    saved_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS paper_notes (
                    paper_id TEXT PRIMARY KEY,
                    content TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                """
            )

    # --- Deduplication & Preference Learning ---
    def record_interaction(
        self,
        paper_id: str,
        status: str,
        domain_tag: str = "",
        organization: str = "",
        title: str = "",
    ) -> None:
        now = dt.datetime.now().isoformat(timespec="seconds")
        delta_map = {"like": 1.5, "queued": 1.5, "ingested": 2.5, "skip": -0.35, "seen": 0.0}
        delta = delta_map.get(status, 0.0)
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO paper_interactions (paper_id, status, domain_tag, organization, title, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(paper_id) DO UPDATE SET
                    status = excluded.status,
                    domain_tag = COALESCE(NULLIF(excluded.domain_tag, ''), paper_interactions.domain_tag),
                    organization = COALESCE(NULLIF(excluded.organization, ''), paper_interactions.organization),
                    title = COALESCE(NULLIF(excluded.title, ''), paper_interactions.title),
                    updated_at = excluded.updated_at
                """,
                (paper_id, status, domain_tag, organization, title, now),
            )
            if domain_tag and delta != 0.0:
                conn.execute(
                    """
                    INSERT INTO domain_weights (domain_tag, score) VALUES (?, ?)
                    ON CONFLICT(domain_tag) DO UPDATE SET
                        score = MAX(-5.0, MIN(20.0, domain_weights.score + excluded.score))
                    """,
                    (domain_tag, delta),
                )

    def get_seen_paper_ids(self, days: int = 30) -> set[str]:
        cutoff = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT paper_id FROM paper_interactions WHERE updated_at >= ?",
                (cutoff,),
            ).fetchall()
        return {r["paper_id"] for r in rows}

    def get_domain_weights(self) -> dict[str, float]:
        with self._conn() as conn:
            rows = conn.execute("SELECT domain_tag, score FROM domain_weights").fetchall()
        return {r["domain_tag"]: float(r["score"]) for r in rows}

    # --- Async Reading Jobs ---
    def upsert_job(
        self,
        job_id: str,
        paper_id: str,
        title: str,
        status: str,
        stage: str,
        progress: int,
        error: str = "",
    ) -> None:
        now = dt.datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO reading_jobs (job_id, paper_id, title, status, stage, progress, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status = excluded.status,
                    stage = excluded.stage,
                    progress = excluded.progress,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (job_id, paper_id, title, status, stage, progress, error, now, now),
            )

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM reading_jobs ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Local Vector Index (Cosine Similarity) ---
    def save_paper_embedding(
        self,
        paper_id: str,
        note_stem: str,
        title: str,
        topic: str,
        summary_text: str,
        embedding: list[float],
    ) -> None:
        today = dt.date.today().isoformat()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO paper_embeddings (paper_id, note_stem, title, topic, summary_text, embedding_json, date_read)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(paper_id) DO UPDATE SET
                    note_stem = excluded.note_stem,
                    title = excluded.title,
                    topic = excluded.topic,
                    summary_text = excluded.summary_text,
                    embedding_json = excluded.embedding_json,
                    date_read = excluded.date_read
                """,
                (paper_id, note_stem, title, topic, summary_text, json.dumps(embedding), today),
            )

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na > 0 and nb > 0 else 0.0

    def search_similar_papers(
        self,
        query_embedding: list[float],
        top_k: int = 4,
        exclude_paper_id: str = "",
    ) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM paper_embeddings").fetchall()
        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            if r["paper_id"] == exclude_paper_id:
                continue
            try:
                emb = json.loads(r["embedding_json"])
                sim = self._cosine(query_embedding, emb)
            except Exception:
                sim = 0.0
            scored.append(
                (
                    sim,
                    {
                        "paper_id": r["paper_id"],
                        "note_stem": r["note_stem"],
                        "title": r["title"],
                        "topic": r["topic"],
                        "summary_text": r["summary_text"],
                        "date_read": r["date_read"],
                        "similarity": round(sim, 3),
                    },
                )
            )
        scored.sort(key=lambda x: -x[0])
        return [item for sim, item in scored[:top_k] if sim > 0.25 or not query_embedding]

    def list_recent_ingested(self, days: int = 7) -> list[dict[str, Any]]:
        cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT paper_id, note_stem, title, topic, summary_text, date_read "
                "FROM paper_embeddings WHERE date_read >= ? ORDER BY date_read DESC",
                (cutoff,),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Reading List ("想看书架": right-swiped papers, zero LLM cost until user chooses to read) ---
    def save_paper_to_list(self, item: dict[str, Any]) -> None:
        now = dt.datetime.now().isoformat(timespec="seconds")
        pid = str(item.get("paper_id") or "").strip()
        if not pid:
            return
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO saved_papers (
                    paper_id, title, title_zh, domain_tag, ccf_rank,
                    organization, authors_json, highlight, pdf_url, saved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(paper_id) DO UPDATE SET
                    title_zh = COALESCE(NULLIF(excluded.title_zh, ''), saved_papers.title_zh),
                    highlight = COALESCE(NULLIF(excluded.highlight, ''), saved_papers.highlight),
                    saved_at = excluded.saved_at
                """,
                (
                    pid,
                    str(item.get("title") or pid),
                    str(item.get("title_zh") or ""),
                    str(item.get("domain_tag") or ""),
                    str(item.get("ccf_rank") or ""),
                    str(item.get("organization") or ""),
                    json.dumps(item.get("authors") or [], ensure_ascii=False),
                    str(item.get("highlight") or ""),
                    str(item.get("pdf_url") or ""),
                    now,
                ),
            )
        self.record_interaction(
            paper_id=pid,
            status="like",
            domain_tag=str(item.get("domain_tag") or ""),
            organization=str(item.get("organization") or ""),
            title=str(item.get("title") or pid),
        )

    def list_saved_papers(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM saved_papers ORDER BY saved_at DESC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["authors"] = json.loads(d.pop("authors_json", "[]") or "[]")
            except Exception:
                d["authors"] = []
            out.append(d)
        return out

    def remove_saved_paper(self, paper_id: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM saved_papers WHERE paper_id = ?", (paper_id,))

    # --- Per-Paper Personal Notes & Excerpts ---
    def get_paper_note(self, paper_id: str) -> dict[str, str]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT paper_id, content, updated_at FROM paper_notes WHERE paper_id = ?",
                (paper_id,),
            ).fetchone()
        if not row:
            return {"paper_id": paper_id, "content": "", "updated_at": ""}
        return dict(row)

    def save_paper_note(self, paper_id: str, content: str) -> dict[str, str]:
        now = dt.datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO paper_notes (paper_id, content, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(paper_id) DO UPDATE SET
                    content = excluded.content,
                    updated_at = excluded.updated_at
                """,
                (paper_id, content, now),
            )
        return {"paper_id": paper_id, "content": content, "updated_at": now}

    # --- Cache Maintenance ---
    def cleanup_old_temp_thumbs(self, max_age_days: int = 7) -> int:
        thumb_dir = self.vault_path / ".paper_wiki_cache" / "thumbs"
        if not thumb_dir.exists():
            return 0
        cutoff_ts = time.time() - max_age_days * 86400
        removed = 0
        for f in thumb_dir.glob("*.png"):
            try:
                if f.stat().st_mtime < cutoff_ts:
                    f.unlink()
                    removed += 1
            except Exception:
                continue
        return removed
