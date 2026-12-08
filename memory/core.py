# -*- coding: utf-8 -*-
"""In-process memory core for the Companion plugin.

Wraps the vendored ``memory`` subpackage (SQLite + BM25, optional FAISS) behind
the three calls the plugin needs::

    core = Core(data_dir)          # data_dir/plugin_data/.../memory
    core.recall("他怕什么", 3)      # -> ["他怕黑", ...]
    core.remember("他说怕黑")       # -> id
    core.forget(item_id)           # soft delete

No external service, no port, no shared database: every install gets its own
SQLite file under its own ``plugin_data`` directory. FAISS and jieba are
optional — without them recall degrades to keyword matching and never raises.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from .search import search as bm25_search, tokenize
from .store import connect, init_db

DEMO_FACTS = (
    ("他说他怕黑，睡觉会留一盏小灯。", "事实", 0.8),
    ("他喜欢在周日早上吃面。", "事实", 0.7),
    ("他答应过带我去看海，还没去。", "计划", 0.6),
    ("他加班到很晚的时候会忘记吃饭。", "事实", 0.7),
    ("他第一次收到我送的礼物那天很开心。", "事件", 0.8),
    ("他不喜欢被人追问在干嘛。", "事实", 0.6),
)


def _now_iso(stamp: float) -> str:
    """Local ISO timestamp.

    Args:
        stamp: Epoch seconds.

    Returns:
        ISO 8601 string.
    """
    return datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


class Core:
    """One private memory database, owned by one plugin install."""

    def __init__(self, data_dir, demo=False, now=None):
        """Open (or create) the database under ``data_dir``.

        Args:
            data_dir: Directory for ``memory.db``; created when missing.
            demo: Seed a few sample facts when the database is empty.
            now: Current timestamp (defaults to ``time.time()``).
        """
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "memory.db"
        self._now = time.time() if now is None else float(now)
        init_db(self.db_path)
        if demo and self.count() == 0:
            self.seed_demo()

    # ---------- 查询 ----------

    def count(self) -> int:
        """Number of active facts.

        Returns:
            Row count.
        """
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM facts WHERE status = 'active'"
            ).fetchone()
            return int(row["n"] if row else 0)
        finally:
            conn.close()

    def recall(self, query, limit=3) -> list[str]:
        """Return memory snippets relevant to a query.

        Args:
            query: What to recall.
            limit: Maximum snippets.

        Returns:
            Text snippets, best first; empty on any failure.
        """
        try:
            rows = bm25_search(str(self.db_path), str(query or ""), int(limit or 3))
        except Exception:  # noqa: BLE001 - memory must never break a reply
            return []
        out = []
        for row in rows:
            text = str(row.get("content") or "").strip()
            if text and text not in out:
                out.append(text)
        return out[: max(1, int(limit or 3))]

    # ---------- 写入 ----------

    def remember(self, text, kind="事件", now=None) -> int | None:
        """Store one fact.

        Args:
            text: What to remember.
            kind: Category label.
            now: Timestamp (defaults to now).

        Returns:
            New fact id, or None when the text is empty or the write failed.
        """
        body = str(text or "").strip()
        if not body:
            return None
        stamp = time.time() if now is None else float(now)
        try:
            tokens = tokenize(body)
        except Exception:  # noqa: BLE001
            tokens = body
        conn = connect(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO facts(content, tokens, category, importance, confidence,"
                " emotion, first_seen, last_seen, status, source)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (body[:500], tokens, kind or "事件", 0.5, 0.7, 0.0, stamp, stamp,
                 "active", "plugin"),
            )
            fact_id = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO facts_fts(tokens, fact_id) VALUES (?,?)",
                (tokens, fact_id),
            )
            conn.commit()
            return fact_id
        except Exception:  # noqa: BLE001
            conn.rollback()
            return None
        finally:
            conn.close()

    def forget(self, item_id) -> bool:
        """Soft-delete one fact.

        Args:
            item_id: Fact id.

        Returns:
            True when a row was archived.
        """
        try:
            fact_id = int(item_id)
        except (TypeError, ValueError):
            return False
        conn = connect(self.db_path)
        try:
            cur = conn.execute(
                "UPDATE facts SET status = 'archived' WHERE id = ?", (fact_id,)
            )
            conn.commit()
            return cur.rowcount > 0
        except Exception:  # noqa: BLE001
            return False
        finally:
            conn.close()

    def seed_demo(self, now=None) -> int:
        """Insert the sample facts used by ``demo_mode``.

        Args:
            now: Timestamp for the rows.

        Returns:
            How many rows were added.
        """
        stamp = time.time() if now is None else float(now)
        added = 0
        for text, kind, _importance in DEMO_FACTS:
            if self.remember(text, kind=kind, now=stamp):
                added += 1
        return added

    # ---------- 面板导出 ----------

    def export_items(self, limit=400) -> list[dict]:
        """Build panel-compatible memory items.

        Args:
            limit: Maximum rows.

        Returns:
            List of item dicts in the shape ``exports/memory_export.json`` uses.
        """
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, content, category, last_seen, importance FROM facts"
                " WHERE status = 'active' ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        except Exception:  # noqa: BLE001
            return []
        finally:
            conn.close()
        items = []
        for row in rows:
            stamp = float(row["last_seen"] or self._now)
            at = _now_iso(stamp)
            items.append({
                "id": int(row["id"]),
                "text": str(row["content"])[:160],
                "kind": str(row["category"] or "事件"),
                "tags": ["记忆"],
                "created_at": at,
                "event_at": at,
                "event_date": at[:10],
                "event_precision": "datetime",
                "refs": {"source_time_start": at, "source_time_end": at,
                         "pinned": bool((row["importance"] or 0) >= 0.8),
                         "source": "core"},
            })
        return items

    def refresh_export(self, path, now=None) -> dict:
        """Rewrite ``exports/memory_export.json`` from the database.

        Args:
            path: Destination file.
            now: Timestamp for ``generated_at``.

        Returns:
            The payload that was written.
        """
        stamp = time.time() if now is None else float(now)
        items = self.export_items()
        stats = {"total": len(items), "daily": {}, "by_kind": {},
                 "top_recalled": [], "recalled_at": _now_iso(stamp),
                 "event_at_missing": 0, "source_time_missing": 0, "export_ms": 0}
        for row in items:
            day = str(row.get("event_date") or "")
            if day:
                stats["daily"][day] = stats["daily"].get(day, 0) + 1
            kind = str(row.get("kind") or "其他")
            stats["by_kind"][kind] = stats["by_kind"].get(kind, 0) + 1
        payload = {"version": 3, "generated_at": _now_iso(stamp),
                   "items": items, "stats": stats}
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                          encoding="utf-8")
        return payload
