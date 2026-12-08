"""Hybrid BM25 + vector retrieval for the independent memory core."""

from __future__ import annotations

import json
import math
import sqlite3
import time

try:
    import faiss
except ImportError:  # 没有 faiss 时只用 BM25
    faiss = None
try:
    import numpy as np
except ImportError:
    np = None

from .embedding import embed
from .search import fts_query, tokenize
from .store import connect
from .vector_index import load as load_index


def _bm25(conn: sqlite3.Connection, query: str, limit: int) -> list[tuple[int, float]]:
    """Return BM25 episode candidates.

    Args:
        conn: Core connection.
        query: Query text.
        limit: Candidate count.

    Returns:
        ``(episode_id, normalized_score)`` pairs.
    """
    tokens = tokenize(query)
    if not tokens:
        return []
    match = fts_query(tokens)
    rows = conn.execute(
        """
        SELECT e.id, bm25(episodes_fts) AS score
        FROM episodes_fts JOIN episodes e ON e.id = episodes_fts.episode_id
        WHERE episodes_fts MATCH ? AND e.status != 'deleted'
        ORDER BY score LIMIT ?
        """,
        (match, limit),
    ).fetchall()
    if not rows:
        return []
    raw = [(int(row["id"]), float(row["score"])) for row in rows]
    lo, hi = min(s for _, s in raw), max(s for _, s in raw)
    return [
        (episode_id, 1.0 if hi - lo < 1e-9 else (hi - score) / (hi - lo))
        for episode_id, score in raw
    ]


def _vector(query: str, index: faiss.Index, limit: int) -> list[tuple[int, float]]:
    """Return vector episode candidates.

    Args:
        query: Query text.
        index: Episode FAISS index.
        limit: Candidate count.

    Returns:
        ``(episode_id, cosine)`` pairs.
    """
    vector = np.asarray(embed(query), dtype=np.float32).reshape(1, -1)
    faiss.normalize_L2(vector)
    scores, ids = index.search(vector, min(limit, index.ntotal))
    return [(int(i), float(s)) for s, i in zip(scores[0], ids[0]) if int(i) >= 0]


def _normalize(values: dict[int, float]) -> dict[int, float]:
    """Min-max normalize a score map.

    Args:
        values: Score map.

    Returns:
        Normalized map.
    """
    if not values:
        return {}
    lo, hi = min(values.values()), max(values.values())
    return {
        i: (1.0 if hi - lo < 1e-9 else (s - lo) / (hi - lo)) for i, s in values.items()
    }


def search_episodes(
    db_path: str,
    query: str,
    k: int = 3,
    candidate: int = 20,
    index_path: str = "",
) -> list[dict]:
    """Search episodes with the core hybrid retriever.

    Args:
        db_path: Core database path.
        query: Query text.
        k: Final result count.
        candidate: Candidate pool per retriever.
        index_path: Optional vector index path.

    Returns:
        Ranked episodes with id and score.
    """
    conn = connect(db_path)
    try:
        bm = dict(_bm25(conn, query, candidate))
        idx = load_index(index_path) if index_path else load_index()
        vec = dict(_vector(query, idx, candidate))
        fused = {}
        for episode_id in set(bm) | set(vec):
            parts = []
            if episode_id in bm:
                parts.append(bm[episode_id])
            if episode_id in vec:
                parts.append(vec[episode_id])
            fused[episode_id] = sum(parts) / len(parts)
        normalized = _normalize(fused)
        meta = {}
        for episode_id in normalized:
            row = conn.execute(
                "SELECT content, metadata FROM episodes WHERE id = ?", (episode_id,)
            ).fetchone()
            metadata = json.loads(row[1] or "{}") if row else {}
            meta[episode_id] = (
                float(metadata.get("importance") or 0.5),
                float(metadata.get("create_time") or 0),
                row[0] if row else "",
            )
        scored = []
        now = time.time()
        for episode_id, score in normalized.items():
            importance, created, content = meta[episode_id]
            days_old = max(0.0, (now - created) / 86400)
            recency = math.exp(-0.01 * days_old)
            scored.append(
                (
                    episode_id,
                    0.5 * score + 0.25 * importance + 0.25 * recency,
                    content,
                )
            )
        scored.sort(key=lambda item: -item[1])
        return [
            {"id": i, "score": round(s, 4), "content": content}
            for i, s, content in scored[:k]
        ]
    finally:
        conn.close()
