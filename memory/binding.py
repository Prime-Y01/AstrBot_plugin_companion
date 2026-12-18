"""Select one owner-scoped memory store and read its panel projection."""

import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .core import DEMO_FACTS
from .hooks.scope import VISIBLE_ATOM, register_scope


def describe(owners, enabled, backend, external, demo):
    state, source = 'unbound', 'none'
    if not enabled or backend == 'none':
        state = 'disabled'
    elif external or backend == 'http':
        state, source = 'external', 'external'
    elif backend != 'core':
        state = 'unavailable'
    elif len(owners) > 1:
        state = 'multiple'
    elif owners:
        state, source = 'bound', 'core'
    elif demo:
        source = 'demo'
    owner = owners[0] if state == 'bound' else ''
    mask = ('***' + (owner[-2:] if len(owner) >= 5 else '')) if owner else ''
    return dict(status=state, source=source, owner_mask=mask, last_write_at=None)


def owner_directory(root, owner, legacy_owner='', *, platform=''):
    """An old unlabelled DB needs one explicit, write-once attribution."""
    root = Path(root)
    digest = lambda value: hashlib.sha256((platform + '\0' + value).encode('utf-8')).hexdigest()
    key = digest(owner)
    if (root / 'memory.db').is_file():
        marker = root / 'legacy-owner.sha256'
        if legacy_owner and not marker.exists():
            try:
                with marker.open('x', encoding='ascii') as f:
                    f.write(digest(legacy_owner))
            except FileExistsError:
                pass
        if not marker.exists():
            raise ValueError('confirm legacy_memory_owner_id in AstrBot configuration')
        recorded = marker.read_text(encoding='ascii')
        if len(recorded) != 64 or any(c not in '0123456789abcdef' for c in recorded):
            raise ValueError('invalid legacy owner marker')
        if key == recorded:
            return root
    return root / 'owners' / key


def read_core(db_path, *, rows=False):
    """One read-only SQLite snapshot for visible facts and actual commit time."""
    uri = Path(db_path).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as conn:
        register_scope(conn)
        conn.execute('BEGIN')
        last = None
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_last_write'").fetchone():
            stamp = conn.execute('SELECT ts FROM companion_last_write WHERE id=1').fetchone()
            if stamp:
                last = datetime.fromtimestamp(stamp[0]).astimezone().isoformat(timespec='seconds')
        items = []
        if rows:
            for ident, body, kind, stamp, weight in conn.execute(f'''
                SELECT id, content, category, coalesce(valid_from,first_seen), importance
                FROM facts AS f WHERE status='active' AND valid_to IS NULL AND {VISIBLE_ATOM}
                ORDER BY id DESC LIMIT 400'''):
                try:
                    at = datetime.fromtimestamp(float(stamp)).astimezone().isoformat(timespec='seconds')
                except (ValueError, TypeError, OverflowError, OSError):
                    at = ''
                items.append(dict(id=ident, text=str(body or '')[:160], kind=kind or '事实',
                                  created_at=at, event_at=at, tags=['记忆'],
                                  refs=dict(pinned=bool(weight and weight >= 0.8))))
        return last, items
