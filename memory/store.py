"""Self-contained memory core: schema and read/write helpers.

The package has no AstrBot imports. The first version is used for a shadow
migration from livingmemory; the production write path is not connected yet.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS core_facts (
    id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    since TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    content TEXT NOT NULL,
    tokens TEXT NOT NULL DEFAULT '',
    category TEXT,
    importance REAL DEFAULT 0.5,
    confidence REAL DEFAULT 0.7,
    emotion REAL DEFAULT 0.0,
    first_seen REAL,
    last_seen REAL,
    recall_count INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    source TEXT,
    source_atom_id INTEGER UNIQUE,
    subject_id TEXT,
    valid_from REAL,
    valid_to REAL,
    supersedes_id INTEGER,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY,
    day TEXT,
    content TEXT NOT NULL,
    tokens TEXT NOT NULL DEFAULT '',
    topic TEXT,
    importance REAL DEFAULT 0.5,
    emotion REAL DEFAULT 0.0,
    recall_count INTEGER DEFAULT 0,
    expires_at REAL,
    status TEXT DEFAULT 'active',
    source_doc_id INTEGER UNIQUE,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS archive (
    id INTEGER PRIMARY KEY,
    src_table TEXT NOT NULL,
    src_id INTEGER NOT NULL,
    content TEXT,
    archived_at TEXT NOT NULL,
    reason TEXT,
    purge_after TEXT
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY,
    atom_id INTEGER NOT NULL,
    msg_id TEXT,
    ts REAL,
    snippet TEXT,
    redacted TEXT,
    hash TEXT
);

CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY,
    period_start TEXT,
    period_end TEXT,
    title TEXT,
    content TEXT NOT NULL,
    topics TEXT,
    importance REAL DEFAULT 0.5,
    source TEXT,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS relations (
    id INTEGER PRIMARY KEY,
    subject_id TEXT NOT NULL,
    target TEXT NOT NULL,
    kind TEXT NOT NULL,
    score REAL DEFAULT 0.5,
    updated_at REAL,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS skills (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    level REAL DEFAULT 0.5,
    notes TEXT,
    last_used REAL,
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS gaps (
    id INTEGER PRIMARY KEY,
    topic TEXT NOT NULL,
    question TEXT,
    status TEXT DEFAULT 'open',
    created_at REAL,
    metadata TEXT
);

CREATE INDEX IF NOT EXISTS idx_facts_status ON facts(status);
CREATE INDEX IF NOT EXISTS idx_facts_category ON facts(category);
CREATE INDEX IF NOT EXISTS idx_episodes_day ON episodes(day);
CREATE INDEX IF NOT EXISTS idx_evidence_atom ON evidence(atom_id);
CREATE INDEX IF NOT EXISTS idx_relations_subject ON relations(subject_id);
CREATE INDEX IF NOT EXISTS idx_skills_name ON skills(name);
CREATE INDEX IF NOT EXISTS idx_gaps_status ON gaps(status);

CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
    tokens, fact_id UNINDEXED, tokenize='unicode61'
);
CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
    tokens, episode_id UNINDEXED, tokenize='unicode61'
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a memory database with WAL and a short busy timeout.

    Args:
        path: Database path.

    Returns:
        Open connection.
    """
    conn = sqlite3.connect(str(path), timeout=1)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 800")
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


def init_db(path: str | Path) -> None:
    """Create the schema and set the schema version.

    Args:
        path: Database path.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()


def certainty(confidence: float | None) -> str:
    """Return a human certainty label from a confidence score.

    Args:
        confidence: Stored confidence (0-1).

    Returns:
        Chinese label.
    """
    value = float(confidence or 0)
    if value >= 0.75:
        return "记得清"
    if value >= 0.45:
        return "大概记得"
    return "只记得有这回事"


def ensure_columns(path: str | Path) -> None:
    """Add newer fact columns to an existing core database.

    Args:
        path: Core database path.
    """
    required = {
        "subject_id": "TEXT",
        "valid_from": "REAL",
        "valid_to": "REAL",
        "supersedes_id": "INTEGER",
        "emotion": "REAL DEFAULT 0.0",
    }
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        existing = {
            row["name"] for row in conn.execute("PRAGMA table_info(facts)").fetchall()
        }
        for column, kind in required.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE facts ADD COLUMN {column} {kind}")
        episode_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(episodes)").fetchall()
        }
        if "emotion" not in episode_columns:
            conn.execute("ALTER TABLE episodes ADD COLUMN emotion REAL DEFAULT 0.0")
        conn.commit()
    finally:
        conn.close()


def dump_metadata(metadata: dict | None) -> str:
    """Serialize metadata for storage.

    Args:
        metadata: Metadata mapping.

    Returns:
        JSON text.
    """
    return json.dumps(metadata or {}, ensure_ascii=False)
