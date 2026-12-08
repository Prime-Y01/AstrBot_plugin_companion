"""Asynchronous owner-instance operations for the Companion memory facade."""

import asyncio
import sqlite3
from contextlib import closing

from .atoms import _terms
from .scope import VISIBLE_ATOM


class MemoryOperations:
    def _ops_enabled(self):
        return bool(self.owner) and self.config.get('memory_enabled') is True

    def _status(self):
        with closing(self.store._connect('ro')) as conn:
            conn.execute('BEGIN')
            row = conn.execute(f"""
                SELECT count(*), count(*) FILTER (WHERE status='active' AND valid_to IS NULL),
                       count(*) FILTER (WHERE status='archived'), count(*) FILTER (WHERE status='deleted')
                FROM facts AS f WHERE {VISIBLE_ATOM}
            """).fetchone()
            indexed = conn.execute(f"""
                SELECT count(DISTINCT f.id) FROM facts_fts JOIN facts AS f ON f.id=facts_fts.fact_id
                WHERE {VISIBLE_ATOM}
            """).fetchone()[0]
        return dict(total=row[0], active=row[1], archived=row[2], deleted=row[3],
                    indexed=indexed, bytes=self.store.db_path.stat().st_size)

    async def status(self):
        if not self._ops_enabled():
            return {}
        try:
            return await asyncio.to_thread(self._status)
        except (sqlite3.Error, OSError):
            return {}

    async def search(self, query, limit=10):
        if not self._ops_enabled() or not isinstance(query, str) or not query.strip():
            return []
        try:
            limit = max(0, min(int(limit), 10))
            if not limit:
                return []
            return await asyncio.to_thread(self.store.recall, query.strip(), 0.0, limit=limit)
        except (sqlite3.Error, OSError, TypeError, ValueError, OverflowError):
            return []

    async def forget(self, atom_id, undo=False):
        if not self._ops_enabled() or type(atom_id) is not int or not 0 < atom_id < 2**63:
            return False
        try:
            return await asyncio.to_thread(self.store.forget, atom_id, undo=undo)
        except (sqlite3.Error, OSError):
            return False

    async def undo(self, atom_id):
        return await self.forget(atom_id, undo=True)

    async def export_jsonl(self, path):
        if not self._ops_enabled():
            return 0
        from .backup import export_jsonl
        return await asyncio.to_thread(export_jsonl, self.store.db_path, path)

    export = export_jsonl

    async def import_jsonl(self, path):
        if not self._ops_enabled():
            return 0
        from .backup import import_jsonl
        return await asyncio.to_thread(import_jsonl, self.store.db_path, path)

    def _rebuild(self):
        with closing(self.store._connect('rw')) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('DELETE FROM facts_fts')
            rows = conn.execute(f'SELECT f.id, f.content FROM facts AS f WHERE {VISIBLE_ATOM}')
            # Keep restorable atoms indexed. The read path enforces their current status.
            conn.executemany('INSERT INTO facts_fts(fact_id, tokens) VALUES (?,?)',
                             ((atom_id, ' '.join(_terms(text))) for atom_id, text in rows))
            conn.execute("INSERT INTO facts_fts(facts_fts) VALUES ('integrity-check')")
            return conn.execute('SELECT COUNT(*) FROM facts_fts').fetchone()[0]

    async def rebuild(self):
        return await asyncio.to_thread(self._rebuild) if self._ops_enabled() else 0
