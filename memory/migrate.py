"""Migrate livingmemory into the independent memory core (shadow copy).

This script never writes the production database. It reads livingmemory in
read-only mode and builds a new core database at ``--target``.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import jieba
except ImportError:  # 没装 jieba 时降级为纯字符切分
    jieba = None

from .store import connect, dump_metadata, init_db

TZ = timezone(timedelta(hours=8))


def tokenize(text: str) -> str:
    """Tokenize Chinese/English text for the FTS tables.

    Args:
        text: Source text.

    Returns:
        Space-separated tokens.
    """
    tokens = [x for x in jieba.cut_for_search(text or "") if x.strip()]
    for run in re.findall(r"[一-鿿]+", text or ""):
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return " ".join(dict.fromkeys(tokens))


def _day(ts: float | None) -> str | None:
    """Convert a timestamp to a local date string.

    Args:
        ts: Unix timestamp.

    Returns:
        YYYY-MM-DD, or None.
    """
    if not ts:
        return None
    return datetime.fromtimestamp(float(ts), TZ).strftime("%Y-%m-%d")


def migrate(source: str, target: str, force: bool = False) -> dict:
    """Build the core database from a livingmemory snapshot.

    Args:
        source: Path to livingmemory.db.
        target: Path to the new core database.
        force: Replace an existing target file.

    Returns:
        Counts and target path.

    Raises:
        SystemExit: When the target exists and ``force`` is false.
    """
    target_path = Path(target)
    if target_path.exists():
        if not force:
            raise SystemExit(f"target exists: {target_path} (use --force)")
        target_path.unlink()
    init_db(target_path)

    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=1)
    src.row_factory = sqlite3.Row
    src.execute("PRAGMA query_only = ON")
    dst = connect(target_path)
    try:
        docs = src.execute(
            "SELECT id, text, metadata FROM documents ORDER BY id"
        ).fetchall()
        atoms = src.execute("SELECT * FROM memory_atoms ORDER BY id").fetchall()

        for doc in docs:
            metadata = json.loads(doc["metadata"] or "{}")
            topics = metadata.get("topics") or []
            dst.execute(
                """
                INSERT INTO episodes(id, day, content, tokens, topic, importance,
                                     recall_count, expires_at, status, source_doc_id, metadata)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    int(doc["id"]),
                    _day(metadata.get("create_time")),
                    doc["text"] or "",
                    tokenize(doc["text"] or ""),
                    topics[0] if topics else None,
                    float(metadata.get("importance") or 0.5),
                    int(metadata.get("access_count") or 0),
                    None,
                    str(metadata.get("status") or "active"),
                    int(doc["id"]),
                    dump_metadata(metadata),
                ),
            )

        for atom in atoms:
            if str(atom["status"] or "active") == "deleted":
                continue
            metadata = json.loads(atom["metadata"] or "{}")
            dst.execute(
                """
                INSERT INTO facts(id, content, tokens, category, importance, confidence,
                                  first_seen, last_seen, recall_count, status, source,
                                  source_atom_id, metadata)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    int(atom["id"]),
                    atom["content"] or "",
                    tokenize(atom["content"] or ""),
                    atom["atom_type"],
                    float(atom["importance"] or 0.5),
                    float(atom["confidence"] or 0.7),
                    atom["created_at"],
                    atom["last_accessed_at"],
                    int(atom["reinforcement_count"] or 0),
                    str(atom["status"] or "active"),
                    "livingmemory.atom",
                    int(atom["id"]),
                    dump_metadata(metadata),
                ),
            )

        dst.execute(
            "INSERT INTO facts_fts(tokens, fact_id) SELECT tokens, id FROM facts"
        )
        dst.execute(
            "INSERT INTO episodes_fts(tokens, episode_id) SELECT tokens, id FROM episodes"
        )
        dst.commit()
        counts = {
            "episodes": dst.execute("SELECT count(*) FROM episodes").fetchone()[0],
            "facts": dst.execute("SELECT count(*) FROM facts").fetchone()[0],
            "facts_fts": dst.execute("SELECT count(*) FROM facts_fts").fetchone()[0],
            "episodes_fts": dst.execute("SELECT count(*) FROM episodes_fts").fetchone()[
                0
            ],
            "target": str(target_path),
            "bytes": target_path.stat().st_size,
        }
        return counts
    finally:
        dst.close()
        src.close()


def main() -> int:
    """Run the migration CLI.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    result = migrate(args.source, args.target, args.force)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
