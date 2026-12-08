"""Stream a versioned logical core backup. The footer hashes all preceding bytes."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from ..store import SCHEMA, SCHEMA_VERSION

_TABLES = ('meta', 'core_facts', 'facts', 'episodes', 'archive', 'evidence',
           'chapters', 'relations', 'skills', 'gaps', 'facts_fts', 'episodes_fts')
_HEADER = {'format': 'companion-memory-jsonl', 'version': 1, 'schema': SCHEMA_VERSION}


def _paths(db_path, path):
    db = Path(db_path).resolve()
    archive = Path(path).absolute()
    for suffix in ('', '-wal', '-shm', '-journal'):
        protected = Path(str(db) + suffix)
        if archive.resolve() == protected.resolve() or (
                archive.exists() and protected.exists() and archive.samefile(protected)):
            raise ValueError('archive aliases the database or its journal')
    return db, archive


def _objects(conn):
    return set(conn.execute("SELECT type,name FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))


def _layout(conn):
    # SQL identifiers come exclusively from our installed schema, never the archive.
    with closing(sqlite3.connect(':memory:')) as reference:
        reference.executescript(SCHEMA)
        if _objects(conn) != _objects(reference):
            raise ValueError('unknown core schema objects')
        layout = {}
        for table in _TABLES:
            info = f'PRAGMA table_xinfo({table})'
            expected = reference.execute(info).fetchall()
            if {row[1:] for row in conn.execute(info)} != {row[1:] for row in expected}:
                raise ValueError(f'unknown schema for {table}')
            columns = [row[1] for row in expected if not row[6]]
            if table == 'meta' or table.endswith('_fts'):
                columns.insert(0, 'rowid')
            layout[table] = columns
    return layout


def _check_version(conn):
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row != (str(SCHEMA_VERSION),):
        raise ValueError('unsupported core schema version')


def _encode(value):
    if isinstance(value, bytes):
        return {'base64': base64.b64encode(value).decode('ascii')}
    if isinstance(value, float) and math.isinf(value):
        return {'real': str(value)}
    return value


def _decode(value):
    if value is None or type(value) is str:
        return value
    if type(value) is int and -(2**63) <= value < 2**63:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if isinstance(value, dict):
        if set(value) == {'base64'} and isinstance(value['base64'], str):
            return base64.b64decode(value['base64'], validate=True)
        if set(value) == {'real'} and value['real'] in ('inf', '-inf'):
            return float(value['real'])
    raise ValueError('invalid SQLite value in backup')


def _line(record):
    return (json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8')


def export_jsonl(db_path, path) -> int:
    """Atomically replace the archive with a snapshot and return its fact count."""
    db, archive = _paths(db_path, path)
    if archive.exists():
        with archive.open('rb') as existing:
            if existing.read(16) == b'SQLite format 3\x00':
                raise ValueError('refusing to replace a SQLite database')
    digest = hashlib.sha256()
    count = 0
    temporary = None
    try:
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
            conn.execute('BEGIN')
            layout = _layout(conn)
            _check_version(conn)
            with tempfile.NamedTemporaryFile(dir=archive.parent, delete=False) as out:
                temporary = Path(out.name)
                header = _line(_HEADER)
                out.write(header)
                digest.update(header)
                for table, columns in layout.items():
                    for row in conn.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY rowid"):
                        data = _line([table, [_encode(value) for value in row]])
                        out.write(data)
                        digest.update(data)
                        if table == 'facts':
                            count += 1
                out.write(_line({'sha256': digest.hexdigest()}))
                out.flush()
                os.fsync(out.fileno())
        os.replace(temporary, archive)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return count


def _parse(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate JSON field')
        return obj

    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique)


def import_jsonl(db_path, path) -> int:
    """Restore into a new or initialized empty core in one write transaction."""
    db, archive = _paths(db_path, path)
    with archive.open('rb') as src:
        header = src.readline()
        obj = _parse(header)
        if obj != _HEADER or type(obj['version']) is not int or type(obj['schema']) is not int:
            raise ValueError('unknown backup format or schema')
        digest = hashlib.sha256(header)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            new_schema = conn.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone() is None
            if new_schema:
                # executescript implicitly commits. Execute our trusted DDL individually.
                for statement in SCHEMA.split(';'):
                    if statement.strip():
                        conn.execute(statement)
            layout = _layout(conn)
            for table in layout:
                condition = " WHERE key IS NOT 'schema_version'" if table == 'meta' else ''
                if conn.execute(f'SELECT 1 FROM {table}{condition} LIMIT 1').fetchone():
                    raise ValueError('destination database is nonempty')
            if not new_schema:
                _check_version(conn)
                conn.execute('DELETE FROM meta')
            inserts = {name: f"INSERT INTO {name}({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})"
                       for name, cols in layout.items()}
            count = 0
            for number, raw in enumerate(src, start=2):
                record = _parse(raw)
                if isinstance(record, dict) and set(record) == {'sha256'}:
                    if record['sha256'] != digest.hexdigest() or src.read(1):
                        raise ValueError('backup digest mismatch or trailing data')
                    _check_version(conn)
                    return count
                if not (isinstance(record, list) and len(record) == 2 and isinstance(record[0], str)
                        and record[0] in layout and isinstance(record[1], list)
                        and len(record[1]) == len(layout[record[0]])):
                    raise ValueError(f'invalid backup row on line {number}')
                table, values = record
                if type(values[0]) is not int:
                    raise ValueError(f'invalid row ID on line {number}')
                conn.execute(inserts[table], tuple(_decode(v) for v in values))
                digest.update(raw)
                if table == 'facts':
                    count += 1
            raise ValueError('missing backup SHA256 footer')
