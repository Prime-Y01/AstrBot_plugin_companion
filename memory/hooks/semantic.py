"""Optional, per-database SQLite cosine index for facts. No implicit embedding client."""
from __future__ import annotations

import hashlib
import heapq
import math
import sqlite3
import struct
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

from .atoms import _epoch
from .scope import VISIBLE_ATOM, register_scope

_LIVE = (f"f.status='active' AND f.valid_to IS NULL AND ({VISIBLE_ATOM}) "
         "AND f.id IN (SELECT fact_id FROM src.facts_fts)")
# Across all instances, a hung third-party provider can occupy only bounded resources.
_WORKERS = threading.BoundedSemaphore(4)
_MAX_DIM = 8192
try:  # AstrBot provides the logger; standalone tests use a quiet fallback.
    from astrbot.api import logger as _LOG
except Exception:  # noqa: BLE001
    class _NullLogger:
        def warning(self, *args, **kwargs):
            pass

    _LOG = _NullLogger()
_SCHEMA = (
    'CREATE TABLE IF NOT EXISTS fact_vector_models ('
    'model TEXT PRIMARY KEY, dimension INTEGER, checkpoint INTEGER NOT NULL DEFAULT 0, updated REAL)',
    'CREATE TABLE IF NOT EXISTS fact_vectors (model TEXT NOT NULL, fact_id INTEGER NOT NULL, '
    'digest BLOB NOT NULL, vector BLOB NOT NULL, PRIMARY KEY(model, fact_id)) WITHOUT ROWID',
)


class _CacheMiss(Exception):
    pass


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).digest()


def _normalized(values):
    if values is None or isinstance(values, (str, bytes, Mapping)) or not 0 < len(values) <= _MAX_DIM:
        return None
    values = tuple(float(v) for v in values)
    norm = math.hypot(*values)
    if not math.isfinite(norm) or not norm:
        return None
    return tuple(v / norm for v in values)


class FactSemanticIndex:
    """Inject a text->vector callable or cache mapping (or lookup callable).

    model_id identifies the embedding space, including provider/model revision.
    Only explicit provider injection allows cache misses to leave the caller's process.
    Construction does no I/O. index_fact/backfill initialize the optional schema.
    """

    def __init__(self, db_path, provider=None, *, model_id, cache=None, timeout_ms=720):
        self.db_path = Path(db_path).resolve()
        self.index_path = self.db_path.with_name(self.db_path.name + '.fact-vectors.sqlite3')
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError('model_id must identify the embedding space')
        self.model_id = model_id
        self.provider = provider
        self.cache = cache.get if isinstance(cache, Mapping) else cache
        self.timeout_ms = max(0, min(720, float(timeout_ms)))
        self._slot = threading.Lock()
        self._cache_lock = threading.Lock()
        self._recent = OrderedDict()
        self._last_search = ('idle', None)
        self._last_index = ('idle', None, None)

    @property
    def enabled(self):
        return self.cache is not None or self.provider is not None

    def _connect(self, mode):
        conn = sqlite3.connect(f'{self.index_path.as_uri()}?mode={mode}', uri=True, timeout=0.03)
        try:
            conn.execute('ATTACH DATABASE ? AS src', (f'{self.db_path.as_uri()}?mode=ro',))
            register_scope(conn)
            conn.create_function('content_digest', 1, _digest, deterministic=True)
        except Exception:
            conn.close()
            raise
        return conn

    def _init(self, conn):
        with conn:
            conn.execute('BEGIN')
            for statement in _SCHEMA:
                conn.execute(statement)
            conn.execute('INSERT OR IGNORE INTO fact_vector_models(model) VALUES (?)', (self.model_id,))

    def _embed(self, text):
        values = self.cache(text) if self.cache is not None else None
        if values is None and self.provider is None:
            raise _CacheMiss
        if values is not None:
            return _normalized(values)
        key = _digest(text)
        with self._cache_lock:
            if key in self._recent:
                self._recent.move_to_end(key)
                return self._recent[key]
        vector = _normalized(self.provider(text))
        if vector is not None:
            with self._cache_lock:
                self._recent[key] = vector
                if len(self._recent) > 128:
                    self._recent.popitem(last=False)
        return vector

    def _bounded(self, operation, deadline):
        """No queued calls. A timed-out callback retains its slot until it returns."""
        if not self.enabled:
            return 'disabled', None
        if time.monotonic() >= deadline:
            return 'timeout', None
        if not self._slot.acquire(blocking=False):
            return 'busy', None
        if not _WORKERS.acquire(blocking=False):
            self._slot.release()
            return 'busy', None
        done = threading.Event()
        result = []

        def run():
            try:
                result.append(('ok', operation()))
            except _CacheMiss:
                result.append(('cache_miss', None))
            except Exception:
                result.append(('error', None))
            finally:
                self._slot.release()
                _WORKERS.release()
                done.set()

        try:
            threading.Thread(target=run, daemon=True, name='fact-semantic').start()
        except RuntimeError:
            self._slot.release()
            _WORKERS.release()
            return 'error', None
        if not done.wait(max(0, deadline - time.monotonic())) or time.monotonic() > deadline:
            return 'timeout', None
        return result[0]

    def _index_row(self, conn, fact_id, text):
        deadline = time.monotonic() + self.timeout_ms / 1000
        state, vec = self._bounded(lambda: self._embed(text), deadline)
        if vec is None:
            return state if state != 'ok' else 'invalid_vector'
        with conn:
            conn.execute('BEGIN')
            dimension = conn.execute('SELECT dimension FROM fact_vector_models WHERE model=?',
                                     (self.model_id,)).fetchone()[0]
            if dimension is not None and dimension != len(vec):
                return 'dimension'
            written = conn.execute(
                'INSERT OR REPLACE INTO fact_vectors(model,fact_id,digest,vector) '
                f'SELECT ?, f.id, content_digest(f.content), ? FROM src.facts f WHERE f.id=? AND f.content=? AND {_LIVE}',
                (self.model_id, struct.pack(f'<{len(vec)}f', *vec), fact_id, text),
            ).rowcount
            if written:
                conn.execute('UPDATE fact_vector_models SET dimension=?,updated=? WHERE model=?',
                             (len(vec), time.time(), self.model_id))
        return 'indexed' if written else 'changed'

    def index_fact(self, fact_id):
        """Index one committed active fact, reusing an already indexed row."""
        started = time.monotonic()
        if not self.enabled:
            self._last_index = ('disabled', 0, time.time())
            return False
        try:
            with closing(self._connect('rwc')) as conn:
                self._init(conn)
                row = conn.execute(
                    'SELECT f.content,v.fact_id FROM src.facts f LEFT JOIN fact_vectors v '
                    f'ON v.fact_id=f.id AND v.model=? AND v.digest=content_digest(f.content) WHERE f.id=? AND {_LIVE}',
                    (self.model_id, fact_id)).fetchone()
                if row is None:
                    reason = 'not_visible'
                elif row[1] is not None:
                    reason = 'already_indexed'
                else:
                    reason = self._index_row(conn, fact_id, row[0])
                    if reason == 'timeout':
                        reason = 'embedding_timeout'
                    elif reason == 'error':
                        reason = 'embedding_error'
        except sqlite3.Error as exc:
            reason = 'sqlite.' + type(exc).__name__
        elapsed = round((time.monotonic() - started) * 1000, 2)
        self._last_index = reason, elapsed, time.time()
        if reason in ('indexed', 'already_indexed'):
            return True
        _LOG.warning('Fact vector indexing failed (%s)', reason)
        return False

    def backfill(self, batch_size=64):
        """Process at most 256 pending IDs in order. Resume after the persisted ID.

        At pass end the cursor wraps, so later calls retry cache misses and edits
        at earlier IDs. A timeout, busy worker or provider exception ends the batch.
        """
        result = dict(scanned=0, indexed=0, skipped=0, checkpoint=0,
                      pass_complete=False, outcome='disabled')
        if not self.enabled:
            return result
        size = max(1, min(256, int(batch_size)))
        try:
            with closing(self._connect('rwc')) as conn:
                self._init(conn)
                cursor = conn.execute('SELECT checkpoint FROM fact_vector_models WHERE model=?',
                                      (self.model_id,)).fetchone()[0]
                result.update(checkpoint=cursor, outcome='ok')
                rows = conn.execute(
                    'SELECT f.id,f.content FROM src.facts f LEFT JOIN fact_vectors v ON '
                    f'v.fact_id=f.id AND v.model=? AND v.digest=content_digest(f.content) WHERE {_LIVE} AND v.fact_id IS NULL '
                    'AND f.id>? ORDER BY f.id LIMIT ?', (self.model_id, cursor, size + 1)).fetchall()
                next_cursor = cursor
                for fact_id, text in rows[:size]:
                    state = self._index_row(conn, fact_id, text)
                    result['scanned'] += 1
                    if state in ('timeout', 'busy', 'error'):
                        result['outcome'] = state
                        break
                    if state == 'indexed':
                        result['indexed'] += 1
                    else:
                        result['skipped'] += 1
                    next_cursor = fact_id
                else:
                    if len(rows) <= size:
                        result['pass_complete'] = True
                        next_cursor = 0
                with conn:
                    conn.execute('UPDATE fact_vector_models SET checkpoint=?,updated=? '
                                 'WHERE model=? AND checkpoint=?',
                                 (next_cursor, time.time(), self.model_id, cursor))
                result['checkpoint'] = conn.execute('SELECT checkpoint FROM fact_vector_models WHERE model=?',
                                                    (self.model_id,)).fetchone()[0]
        except sqlite3.Error:
            result['outcome'] = 'error'
        return result

    def search(self, query, *, limit=3, min_score=0.72, timeout_ms=None):
        started = time.monotonic()
        budget = self.timeout_ms if timeout_ms is None else min(self.timeout_ms, max(0, timeout_ms))
        deadline = started + budget / 1000
        limit = max(0, min(64, int(limit)))

        def rank():
            with closing(self._connect('ro')) as conn:
                model = conn.execute('SELECT dimension FROM fact_vector_models WHERE model=?',
                                     (self.model_id,)).fetchone()
                if not model or not model[0]:
                    return []
                vec = self._embed(query)
                if vec is None or len(vec) != model[0] or time.monotonic() >= deadline:
                    return []
                codec = struct.Struct(f'<{len(vec)}f')
                heap = []
                now = time.time()
                conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
                rows = conn.execute(
                    'SELECT f.id,f.content,f.source,COALESCE(f.valid_from,f.first_seen,f.last_seen),'
                    'v.vector FROM fact_vectors v JOIN src.facts f ON f.id=v.fact_id AND v.digest=content_digest(f.content) '
                    f'WHERE v.model=? AND {_LIVE}', (self.model_id,))
                for fact_id, text, source, stamp, blob in rows:
                    if time.monotonic() >= deadline:
                        return []
                    stamp = _epoch(stamp)
                    if (stamp is not None and stamp > now) or len(blob) != codec.size:
                        continue
                    cosine = sum(a*b for a,b in zip(vec, codec.unpack(blob)))
                    if math.isfinite(cosine) and cosine >= min_score:
                        item = (min(cosine, 1.0), fact_id, text, source, stamp)
                        if len(heap) < limit:
                            heapq.heappush(heap, item)
                        elif item > heap[0]:
                            heapq.heapreplace(heap, item)
                return [dict(id=fact_id, text=text, source=source, ts=stamp, score=score)
                        for score, fact_id, text, source, stamp in sorted(heap, reverse=True)]

        if not limit or not query:
            return []
        state, rows = self._bounded(rank, deadline)
        self._last_search = state, round((time.monotonic() - started) * 1000, 2)
        return rows or []

    def status(self):
        state, elapsed = self._last_search
        reason, index_ms, index_time = self._last_index
        info = dict(enabled=self.enabled, model_id=self.model_id, indexed=0, checkpoint=0,
                    dimension=None, updated=None, last_search=state, last_search_ms=elapsed,
                    last_index=reason, last_index_ms=index_ms, last_index_at=index_time)
        try:
            with closing(self._connect('ro')) as conn:
                row = conn.execute(
                    'SELECT dimension,checkpoint,updated,(SELECT COUNT(*) FROM fact_vectors v '
                    f'JOIN src.facts f ON f.id=v.fact_id AND v.digest=content_digest(f.content) WHERE v.model=m.model AND {_LIVE}) '
                    'FROM fact_vector_models m WHERE model=?', (self.model_id,)).fetchone()
                if row:
                    info.update(dimension=row[0], checkpoint=row[1], updated=row[2], indexed=row[3])
        except sqlite3.Error:
            pass
        return info
