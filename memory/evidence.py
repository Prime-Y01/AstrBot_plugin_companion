"""Provenance helpers for the independent memory core.

Evidence is deliberately small: one to three message ids plus short snippets per
fact. Full conversation text stays in the conversation log, never in the memory
database.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import sqlite3
from typing import Any

try:
    import jieba
except ImportError:  # 没装 jieba 时降级为纯字符切分
    jieba = None

_SECRET = (os.environ.get("DSH_MEMORY_EVIDENCE_KEY") or "dsh-local-evidence").encode()
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_QQ = re.compile(r"(?<!\d)\d{5,12}(?!\d)")
_ID = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_TOKEN = re.compile(r"sk" + r"-[A-Za-z0-9_-]{8,}")  # 哨兵：识别云端 key 并打码


def redact(text: str) -> str:
    """Redact common secrets and long numeric identifiers.

    Args:
        text: Raw snippet.

    Returns:
        Redacted snippet.
    """
    text = _TOKEN.sub("<SECRET:token>", text or "")
    text = _ID.sub("<SECRET:id>", text)
    text = _PHONE.sub("<SECRET:phone>", text)
    text = _QQ.sub("<SECRET:number>", text)
    for term in filter(None, os.environ.get("DSH_MEMORY_REDACT_TERMS", "").split(",")):
        text = text.replace(term.strip(), "<SECRET:term>")
    return text


def _tokens(text: str) -> set[str]:
    """Return light CJK/ASCII tokens for overlap scoring.

    Args:
        text: Source text.

    Returns:
        Token set.
    """
    out = {x for x in jieba.cut(text or "") if x.strip()}
    for run in re.findall(r"[一-鿿]+", text or ""):
        out.update(run[i : i + 2] for i in range(len(run) - 1))
    return out


def _hash(text: str) -> str:
    """Return a keyed hash for a snippet.

    Args:
        text: Raw text.

    Returns:
        Hex HMAC.
    """
    return hmac.new(_SECRET, (text or "").encode("utf-8"), hashlib.sha256).hexdigest()


def pick_evidence(
    content: str, messages: list[dict[str, Any]], limit: int = 3
) -> list[dict[str, Any]]:
    """Pick up to ``limit`` messages that best support a fact.

    Args:
        content: Fact content.
        messages: Candidate messages with ``msg_id``/``id``, ``ts``/``timestamp``,
            and ``text``/``content``.
        limit: Maximum evidence rows.

    Returns:
        Evidence dicts with msg_id, ts, snippet, redacted, hash.
    """
    target = _tokens(content)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for index, message in enumerate(messages):
        text = str(message.get("text") or message.get("content") or "").strip()
        if not text:
            continue
        overlap = len(target & _tokens(text))
        scored.append((overlap, -index, message))
    scored.sort(key=lambda item: (-item[0], -item[1]))
    positive = [item for item in scored if item[0] > 0]
    picked = (positive or scored)[: max(1, limit)]
    out = []
    for _, _, message in picked:
        text = str(message.get("text") or message.get("content") or "").strip()
        out.append(
            {
                "msg_id": str(message.get("msg_id") or message.get("id") or ""),
                "ts": float(message.get("ts") or message.get("timestamp") or 0),
                "snippet": text[:160],
                "redacted": redact(text)[:160],
                "hash": _hash(text),
            }
        )
    return out


def add_evidence(
    conn: sqlite3.Connection,
    atom_id: int,
    messages: list[dict[str, Any]],
    content: str,
    limit: int = 3,
) -> int:
    """Insert provenance rows for one fact.

    Args:
        conn: Open core connection.
        atom_id: Fact id.
        messages: Candidate messages.
        content: Fact content.
        limit: Maximum evidence rows.

    Returns:
        Number of rows inserted.
    """
    rows = pick_evidence(content, messages, limit)
    for row in rows:
        conn.execute(
            "INSERT INTO evidence(atom_id, msg_id, ts, snippet, redacted, hash) "
            "VALUES (?,?,?,?,?,?)",
            (
                atom_id,
                row["msg_id"],
                row["ts"],
                row["snippet"],
                row["redacted"],
                row["hash"],
            ),
        )
    return len(rows)


def get_evidence(conn: sqlite3.Connection, atom_id: int) -> list[dict[str, Any]]:
    """Read provenance rows for one fact.

    Args:
        conn: Open core connection.
        atom_id: Fact id.

    Returns:
        Evidence rows (redacted only for output).
    """
    rows = conn.execute(
        "SELECT msg_id, ts, redacted FROM evidence WHERE atom_id = ? ORDER BY id",
        (atom_id,),
    ).fetchall()
    return [dict(row) for row in rows]
