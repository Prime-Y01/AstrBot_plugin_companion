"""Lexical atom storage over an already initialized Companion core database."""

from __future__ import annotations

import json
import math
import re
import sqlite3

from .scope import VISIBLE_ATOM, register_scope
import time
import unicodedata
from contextlib import closing
from datetime import datetime
from pathlib import Path


_SOURCE = "after_chat"
# Hurt/argument memories: demoted on neutral messages, kept when asked about.
_CONFLICT = re.compile(
    r"(吵架|别扭|委屈|冷战|生气|不理我|心里有点堵|难受|哭了|失望|失约|食言|隔了很久才)"
)
# Question scaffolding and fillers: matching on these alone must not inject a
# memory ("今天天气怎么样" should not pull in an unrelated fact).
_STOP = {
    "今天", "现在", "刚才", "帮我", "请问", "怎么", "什么", "为什么", "多少",
    "可以", "能否", "是否", "我们", "你们", "他们", "自己", "知道", "告诉",
    "一个", "一下", "这个", "那个", "然后", "还是", "就是", "没有", "已经",
    "是不是", "有没有", "怎么样", "什么样", "怎么办",
}
# Common paraphrase bridges. Keys and values are single bigrams or short words
# that the caller's question may use instead of the stored wording.
_EXPAND = {
    "猫": ("养", "橘猫"),
    "多大": ("岁", "年纪"),
    "工作": ("做", "设计", "上班", "职业"),
    "在哪": ("在", "落", "放", "位置"),
    "哪条线": ("地铁", "号线"),
    "什么颜色": ("色",),
    "几点": ("点", "起床"),
    "什么时候": ("时间", "哪天"),
}
_HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
_RUN = re.compile(rf"[{_HAN}]+|[^\W_{_HAN}]+")
_HAN_CHAR = re.compile(rf"[{_HAN}]")


def _terms(text: str) -> dict[str, None]:
    """Use the same Chinese bigrams as both versions of the core index."""
    terms = {}
    for match in _RUN.finditer(unicodedata.normalize("NFKC", text).casefold()):
        run = match.group()
        if len(run) > 1 and _HAN_CHAR.match(run):
            for i in range(len(run) - 1):
                terms[run[i:i + 2]] = None
        else:
            terms[run] = None
    return terms


def _epoch(value) -> float | None:
    try:
        stamp = float(value)
    except (ValueError, TypeError):
        if not isinstance(value, str):
            return None
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except (ValueError, OSError, OverflowError):
            return None
    return stamp if math.isfinite(stamp) else None


# These attributes describe one current value for a subject. Open-ended verbs
# (plans, possessions, habits, etc.) can have several simultaneous objects.
_NAME = r"[\w· -]{1,40}"
_ATTRIBUTE = r"名字|姓名|昵称|生日|出生日期|血型|现住址|住址|职业|队长|首都|负责人|最喜欢的[\w]{1,12}"
_SLOT_PATTERNS = (
    (re.compile(rf"(?P<subject>{_NAME})的(?P<attr>{_ATTRIBUTE})(?:现在|目前)?是(?P<value>{_NAME})"), None),
    (re.compile(rf"(?P<subject>我)(?:现在|目前)?(?:的名字是|叫)(?P<value>{_NAME})"), "名字"),
    (re.compile(rf"(?P<subject>[\w· -]{{1,30}}?)(?:现在|目前)?住在(?P<value>{_NAME})"), "住址"),
    (re.compile(rf"(?P<subject>[\w· -]{{1,30}}?)(?:的)?总部(?:现在|目前)?在(?P<value>{_NAME})"), "总部"),
    (re.compile(rf"(?P<subject>我)(?:现在|目前)?(?P<attr>最喜欢的[\w]{{1,12}})是(?P<value>{_NAME})"), None),
)
_PREFERENCE = re.compile(rf"我(?:现在|目前)?(?:不再喜欢|不喜欢|喜欢)(?P<object>{_NAME})")


def _slot(text: str) -> tuple[str, str] | None:
    text = unicodedata.normalize('NFKC', text).strip().casefold().rstrip('。.!！').strip()
    text = re.sub(r'^(?:请)?记住[:, ]+', '', text)
    text = re.sub(r'^(?:现在|目前)(?=我)', '', text)
    # Leave conditionals, embedded clauses and qualified values as free text.
    if re.search(r'如果|假如|的时候|因为|但是|而且|也喜欢|还是|可能|吗|是不是', text):
        return None
    for pattern, attr in _SLOT_PATTERNS:
        match = pattern.fullmatch(text)
        if match:
            predicate = attr or match['attr']
            predicate = {'姓名': '名字', '现住址': '住址'}.get(predicate, predicate)
            return match['subject'].strip(), predicate
    match = _PREFERENCE.fullmatch(text)
    if match and not re.search(r'和|或者|以及|也不喜欢|也讨厌', match['object']):
        return '我', '喜欢:' + match['object'].strip()
    return None


def _metadata(raw):
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _link_versions(conn, atom_id, slot, window_key, stamp):
    """Insert into event-time order, including legacy window-only hook rows."""
    versions = [(stamp, atom_id, 'active', None, None, {'window_key': window_key})]
    rows = conn.execute(
        "SELECT id, content, COALESCE(valid_from, first_seen), status, valid_to, supersedes_id, metadata "
        "FROM facts WHERE source=? AND id<>?", (_SOURCE, atom_id),
    )
    for row_id, content, when, status, end, prev, raw in rows:
        meta = _metadata(raw)
        if 'predicate' in meta and (meta.get('subject'), meta['predicate']) != slot:
            continue
        when = _epoch(when)
        if not meta.get('window_key') or when is None:
            continue
        if status not in ('active', 'deleted', 'superseded'):
            continue
        if status == 'superseded' and not meta.get('superseded_by'):
            continue  # A different subsystem owns this invalidation.
        if _slot(content) == slot:
            versions.append((when, row_id, status, end, prev, meta))
    versions.sort(key=lambda v: v[:2])
    for i, (_, row_id, status, end, prev, meta) in enumerate(versions):
        updated = dict(meta, subject=slot[0], predicate=slot[1])
        prior_id = versions[i - 1][1] if i else None
        next_status, next_end = status, end
        if i + 1 < len(versions):
            successor_time, successor_id = versions[i + 1][:2]
            updated['superseded_by'] = successor_id
            if status == 'deleted':
                deleted_at = _epoch(end)
                next_end = min(successor_time, deleted_at) if deleted_at is not None else successor_time
            else:
                next_status, next_end = 'superseded', successor_time
        if (next_status, next_end, prior_id, updated) != (status, end, prev, meta):
            conn.execute(
                'UPDATE facts SET status=?, valid_to=?, supersedes_id=?, metadata=? WHERE id=?',
                (next_status, next_end, prior_id, json.dumps(updated, ensure_ascii=False), row_id),
            )


class AtomStore:
    """Short-lived SQLite connections. The caller owns schema initialization."""

    def __init__(self, db_path: str | Path, config=None):
        self.db_path = Path(db_path).resolve()
        from .providers import semantic_index
        self.semantic = semantic_index(self.db_path, config or {})
        self.semantic_min_score = float((config or {}).get('memory_semantic_min_score', 0.70))

    def _connect(self, mode: str) -> sqlite3.Connection:
        conn = sqlite3.connect(f"{self.db_path.as_uri()}?mode={mode}", uri=True, timeout=.12)
        register_scope(conn)
        return conn

    def recall(self, query: str, min_score: float, limit: int = 3) -> list[dict]:
        """Apply min_score to lexical coverage weighted by recency and importance."""
        started = time.monotonic()
        limit = max(0, min(50, int(limit)))
        now = time.time()
        terms = [term for term in _terms(query) if term not in _STOP]
        if not query.strip() or not limit:
            return []
        query_terms = set(terms)
        candidates = {}
        with closing(self._connect("ro")) as conn:
            conn.execute("BEGIN")
            # Bound each FTS expression and inspect matches across the whole query.
            for offset in range(0, len(terms), 96):
                expression = " OR ".join(f'"{term}"' for term in terms[offset:offset + 96])
                rows = conn.execute(
                    "SELECT f.id, f.content, f.source, COALESCE(f.valid_from, f.first_seen, f.last_seen), "
                    "COALESCE(f.last_seen, f.valid_from, f.first_seen), CAST(f.importance AS REAL) "
                    "FROM facts_fts CROSS JOIN facts f ON f.id = facts_fts.fact_id "
                    f"WHERE ({VISIBLE_ATOM}) AND facts_fts MATCH ? AND f.status = 'active' AND f.valid_to IS NULL "
                    "ORDER BY rank LIMIT 64", (expression,),
                )
                for atom_id, text, source, stamp, seen, importance in rows:
                    if atom_id in candidates:
                        continue
                    body_terms = _terms(text)
                    shared = len(query_terms.intersection(body_terms))
                    if not shared:
                        continue
                    coverage = shared / min(len(query_terms), len(body_terms))
                    seen = _epoch(seen)
                    freshness = 0 if seen is None else 1 / (1 + max(0, now - seen) / (30 * 86400))
                    weight = 0.5 if importance is None else max(0, min(1, importance))
                    score = coverage * (0.8 + 0.1 * freshness + 0.1 * weight)
                    # Old arguments and hurt should not surface on a neutral
                    # hello; demote them unless the message itself is about that.
                    if _CONFLICT.search(text):
                        score *= 1.25 if _CONFLICT.search(query) else 0.45
                    if not score >= min_score:
                        continue
                    candidates[atom_id] = (score, shared, {
                        "id": atom_id, "text": text, "score": score,
                        "source": source, "ts": _epoch(stamp),
                    })
        ordered = sorted(candidates.values(), key=lambda item: (-item[0], -item[1], -item[2]["id"]))
        lexical = [item[2] for item in ordered[:limit]]
        if not _CONFLICT.search(query):
            # A neutral hello must not surface old arguments even when the
            # semantic index is disabled and only lexical recall is available.
            lexical = [row for row in lexical if not _CONFLICT.search(str(row.get("text") or ""))]
        remaining = int(660 - 1000 * (time.monotonic() - started))
        if self.semantic is None or remaining <= 0:
            return lexical
        threshold = max(self.semantic_min_score, min_score)
        if _CONFLICT.search(query):
            # When he asks about an old hurt, accept weaker matches so the
            # memory can actually answer instead of staying buried.
            threshold = min(threshold, 0.5)
        try:
            semantic = self.semantic.search(query, limit=limit, min_score=threshold, timeout_ms=remaining)
        except Exception:
            return lexical
        seen = {row["id"] for row in semantic}
        merged = semantic + [row for row in lexical if row["id"] not in seen]
        if _CONFLICT.search(query):
            # Asked about the row: surface the hurt memories first.
            merged.sort(key=lambda row: 0 if _CONFLICT.search(str(row.get("text") or "")) else 1)
        else:
            merged = [row for row in merged if not _CONFLICT.search(str(row.get("text") or ""))]
        return merged[:limit]

    def remember(self, text: str, window_key: str, stamp: float) -> int | None:
        """Atomically add a fact and its index entry once per source window."""
        body = text.strip()
        stamp = _epoch(stamp)
        if not body or not window_key or stamp is None:
            return None
        tokens = " ".join(_terms(body))
        metadata = json.dumps({"window_key": window_key}, ensure_ascii=False)
        with closing(self._connect("rw")) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            # Historical and deleted rows still own their source window, even
            # after another writer adds metadata or changes the JSON formatting.
            windows = conn.execute('SELECT metadata FROM facts WHERE source=?', (_SOURCE,))
            if any(_metadata(raw).get('window_key') == window_key for raw, in windows):
                return None
            cur = conn.execute(
                "INSERT INTO facts(content, tokens, first_seen, last_seen, valid_from, source, metadata) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (body, tokens, stamp, stamp, stamp, _SOURCE, metadata),
            )
            atom_id = cur.lastrowid
            conn.execute("INSERT INTO facts_fts(tokens, fact_id) VALUES (?, ?)", (tokens, atom_id))
            slot = _slot(body)
            if slot:
                _link_versions(conn, atom_id, slot, window_key, stamp)
            conn.execute('CREATE TABLE IF NOT EXISTS companion_last_write '
                         '(id INTEGER PRIMARY KEY, ts REAL NOT NULL)')
            conn.execute('INSERT OR REPLACE INTO companion_last_write VALUES (1, ?)', (time.time(),))
        if self.semantic is not None:
            try:
                self.semantic.index_fact(atom_id)
            except Exception:
                pass  # Backfill can retry; the atom and lexical index committed together.
        return atom_id

    def forget(self, atom_id: int, undo: bool = False) -> bool:
        """Soft-delete an active fact, or restore a previously soft-deleted fact."""
        with closing(self._connect("rw")) as conn, conn:
            if undo:
                conn.execute('BEGIN IMMEDIATE')
                row = conn.execute('SELECT metadata FROM facts WHERE id=?', (atom_id,)).fetchone()
                if row is None or _metadata(row[0]).get('superseded_by') is not None:
                    return False
                cur = conn.execute(
                    "UPDATE facts AS f SET status='active', valid_to=NULL "
                    f"WHERE ({VISIBLE_ATOM}) AND f.id=? AND f.status='deleted' AND valid_to IS NOT NULL "
                    "AND NOT EXISTS (SELECT 1 FROM facts successor "
                    "WHERE successor.supersedes_id=f.id)", (atom_id,),
                )
            else:
                cur = conn.execute(
                    "UPDATE facts AS f SET status='deleted', valid_to=? "
                    f"WHERE ({VISIBLE_ATOM}) AND f.id=? AND f.status='active' AND valid_to IS NULL", (time.time(), atom_id),
                )
            return cur.rowcount == 1
