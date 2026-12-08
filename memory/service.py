"""Local HTTP API for the independent memory core.

The service binds to 127.0.0.1 only. AstrBot, identity, and the panel are clients;
none of them opens the SQLite file directly.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jieba

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from .evidence import add_evidence, get_evidence
from .forgetting import strength
from .retrieval import search_episodes
from .store import certainty, connect, ensure_columns
from .vector_index import append_episode

DEFAULT_PORT = 6195


def tokenize(text: str) -> str:
    """Tokenize text for FTS inserts.

    Args:
        text: Content.

    Returns:
        Space-separated tokens.
    """
    tokens = [x for x in jieba.cut_for_search(text or "") if x.strip()]
    for run in re.findall(r"[一-鿿]+", text or ""):
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return " ".join(dict.fromkeys(tokens))


class MemoryHandler(BaseHTTPRequestHandler):
    """HTTP handler for memory operations."""

    server_version = "DSHMemory/1.0"

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        token = getattr(self.server, "token", "")
        return not token or self.headers.get("X-DSH-Token") == token

    def do_GET(self) -> None:
        if not self._authorized():
            self._send(401, {"error": "unauthorized"})
            return
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            conn = connect(self.server.db_path)
            try:
                counts = {
                    "facts": conn.execute("select count(*) from facts").fetchone()[0],
                    "episodes": conn.execute(
                        "select count(*) from episodes"
                    ).fetchone()[0],
                    "evidence": conn.execute(
                        "select count(*) from evidence"
                    ).fetchone()[0],
                    "chapters": conn.execute(
                        "select count(*) from chapters"
                    ).fetchone()[0],
                    "relations": conn.execute(
                        "select count(*) from relations"
                    ).fetchone()[0],
                    "skills": conn.execute("select count(*) from skills").fetchone()[0],
                    "gaps": conn.execute("select count(*) from gaps").fetchone()[0],
                }
                self._send(200, {"ok": True, "counts": counts})
            finally:
                conn.close()
            return
        if parsed.path == "/search":
            query = (parse_qs(parsed.query).get("q") or [""])[0]
            limit = int((parse_qs(parsed.query).get("limit") or ["10"])[0])
            self._send(
                200,
                {
                    "results": search_episodes(
                        self.server.db_path,
                        query,
                        limit,
                        index_path=self.server.index_path,
                    )
                },
            )
            return
        match = re.fullmatch(r"/memory/(\d+)", parsed.path)
        if match:
            layer = (parse_qs(parsed.query).get("layer") or ["fact"])[0]
            table = "episodes" if layer == "episode" else "facts"
            conn = connect(self.server.db_path)
            try:
                if table == "facts":
                    row = conn.execute(
                        "select id, content, status, confidence, emotion, first_seen,"
                        " valid_from, valid_to, supersedes_id from facts where id = ?",
                        (int(match.group(1)),),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "select id, content, status, emotion, importance, metadata"
                        " from episodes where id = ?",
                        (int(match.group(1)),),
                    ).fetchone()
                if row is None:
                    self._send(404, {"error": "not found"})
                    return
                payload = {
                    "id": row["id"],
                    "content": row["content"],
                    "status": row["status"],
                    "emotion": row["emotion"],
                }
                now = time.time()
                if table == "facts":
                    age_days = max(0.0, (now - float(row["first_seen"] or now)) / 86400)
                    payload["confidence"] = row["confidence"]
                    payload["certainty"] = certainty(row["confidence"])
                    payload["valid_from"] = row["valid_from"]
                    payload["valid_to"] = row["valid_to"]
                    payload["supersedes_id"] = row["supersedes_id"]
                    payload["evidence"] = get_evidence(conn, row["id"])
                    payload["strength"] = round(
                        strength(row["confidence"], row["emotion"], age_days), 4
                    )
                else:
                    metadata = json.loads(row["metadata"] or "{}")
                    created = float(metadata.get("create_time") or now)
                    age_days = max(0.0, (now - created) / 86400)
                    payload["strength"] = round(
                        strength(row["importance"], row["emotion"], age_days), 4
                    )
                payload["age_days"] = round(age_days, 2)
                self._send(200, payload)
            finally:
                conn.close()
            return
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._authorized():
            self._send(401, {"error": "unauthorized"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, {"error": "invalid json"})
            return
        if self.path == "/ingest":
            self._ingest(body)
            return
        if self.path == "/delete":
            self._delete(body)
            return
        self._send(404, {"error": "not found"})

    def _ingest(self, body: dict) -> None:
        conn = connect(self.server.db_path)
        try:
            created = {
                "facts": [],
                "episodes": [],
                "chapters": [],
                "relations": [],
                "skills": [],
                "gaps": [],
            }
            vector_errors = []
            pending_vectors = []
            conn.execute("BEGIN IMMEDIATE")
            for fact in body.get("facts") or []:
                content = str(fact.get("content") or "").strip()
                if not content:
                    continue
                source_atom_id = fact.get("source_atom_id")
                if source_atom_id:
                    exists = conn.execute(
                        "SELECT 1 FROM facts WHERE source_atom_id = ?",
                        (int(source_atom_id),),
                    ).fetchone()
                    if exists:
                        continue
                now = time.time()
                supersedes = fact.get("supersedes_id")
                if supersedes:
                    conn.execute(
                        "UPDATE facts SET status = 'superseded', valid_to = ? WHERE id = ?",
                        (now, int(supersedes)),
                    )
                cur = conn.execute(
                    """
                    INSERT INTO facts(content, tokens, category, importance, confidence,
                                      emotion, first_seen, last_seen, status, source,
                                      subject_id, valid_from, valid_to, supersedes_id,
                                      source_atom_id, metadata)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        content,
                        tokenize(content),
                        fact.get("category"),
                        float(fact.get("importance") or 0.5),
                        float(fact.get("confidence") or 0.7),
                        float(fact.get("emotion") or 0.0),
                        fact.get("first_seen") or now,
                        fact.get("last_seen") or now,
                        str(fact.get("status") or "active"),
                        str(fact.get("source") or "api"),
                        str(fact.get("subject_id") or "owner"),
                        fact.get("valid_from") or now,
                        None,
                        int(supersedes) if supersedes else None,
                        int(source_atom_id) if source_atom_id else None,
                        json.dumps(fact.get("metadata") or {}, ensure_ascii=False),
                    ),
                )
                fact_id = int(cur.lastrowid)
                conn.execute(
                    "INSERT INTO facts_fts(tokens, fact_id) VALUES (?,?)",
                    (tokenize(content), fact_id),
                )
                if fact.get("messages"):
                    add_evidence(conn, fact_id, fact["messages"], content)
                created["facts"].append(fact_id)
            for episode in body.get("episodes") or []:
                content = str(episode.get("content") or "").strip()
                if not content:
                    continue
                source_doc_id = episode.get("source_doc_id")
                if source_doc_id:
                    exists = conn.execute(
                        "SELECT 1 FROM episodes WHERE source_doc_id = ?",
                        (int(source_doc_id),),
                    ).fetchone()
                    if exists:
                        continue
                cur = conn.execute(
                    """
                    INSERT INTO episodes(day, content, tokens, topic, importance, emotion,
                                         recall_count, expires_at, status, source_doc_id,
                                         metadata)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        episode.get("day"),
                        content,
                        tokenize(content),
                        episode.get("topic"),
                        float(episode.get("importance") or 0.5),
                        float(episode.get("emotion") or 0.0),
                        int(episode.get("recall_count") or 0),
                        episode.get("expires_at"),
                        str(episode.get("status") or "active"),
                        int(source_doc_id) if source_doc_id else None,
                        json.dumps(episode.get("metadata") or {}, ensure_ascii=False),
                    ),
                )
                episode_id = int(cur.lastrowid)
                conn.execute(
                    "INSERT INTO episodes_fts(tokens, episode_id) VALUES (?,?)",
                    (tokenize(content), episode_id),
                )
                created["episodes"].append(episode_id)
                pending_vectors.append((episode_id, content))
            for chapter in body.get("chapters") or []:
                content = str(chapter.get("content") or "").strip()
                if not content:
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO chapters(period_start, period_end, title, content,
                                         topics, importance, source, metadata)
                    VALUES (?,?,?,?,?,?,?,?)
                    """,
                    (
                        chapter.get("period_start"),
                        chapter.get("period_end"),
                        chapter.get("title"),
                        content,
                        json.dumps(chapter.get("topics") or [], ensure_ascii=False),
                        float(chapter.get("importance") or 0.5),
                        str(chapter.get("source") or "api"),
                        json.dumps(chapter.get("metadata") or {}, ensure_ascii=False),
                    ),
                )
                created["chapters"].append(int(cur.lastrowid))
            for relation in body.get("relations") or []:
                if not relation.get("subject_id") or not relation.get("kind"):
                    continue
                now = time.time()
                cur = conn.execute(
                    """
                    INSERT INTO relations(subject_id, target, kind, score, updated_at, metadata)
                    VALUES (?,?,?,?,?,?)
                    """,
                    (
                        str(relation["subject_id"]),
                        str(relation.get("target") or ""),
                        str(relation["kind"]),
                        float(relation.get("score") or 0.5),
                        float(relation.get("updated_at") or now),
                        json.dumps(relation.get("metadata") or {}, ensure_ascii=False),
                    ),
                )
                created["relations"].append(int(cur.lastrowid))
            for skill in body.get("skills") or []:
                name = str(skill.get("name") or "").strip()
                if not name:
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO skills(name, level, notes, last_used, metadata)
                    VALUES (?,?,?,?,?)
                    """,
                    (
                        name,
                        float(skill.get("level") or 0.5),
                        skill.get("notes"),
                        skill.get("last_used"),
                        json.dumps(skill.get("metadata") or {}, ensure_ascii=False),
                    ),
                )
                created["skills"].append(int(cur.lastrowid))
            for gap in body.get("gaps") or []:
                topic = str(gap.get("topic") or "").strip()
                if not topic:
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO gaps(topic, question, status, created_at, metadata)
                    VALUES (?,?,?,?,?)
                    """,
                    (
                        topic,
                        gap.get("question"),
                        str(gap.get("status") or "open"),
                        float(gap.get("created_at") or time.time()),
                        json.dumps(gap.get("metadata") or {}, ensure_ascii=False),
                    ),
                )
                created["gaps"].append(int(cur.lastrowid))
            conn.commit()
            for episode_id, content in pending_vectors:
                try:
                    append_episode(episode_id, content, path=self.server.index_path)
                except Exception as exc:
                    vector_errors.append({episode_id: f"{type(exc).__name__}: {exc}"})
            self._send(
                200,
                {"ok": True, "created": created, "vector_errors": vector_errors},
            )
        except Exception as exc:
            conn.rollback()
            self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            conn.close()

    def _delete(self, body: dict) -> None:
        layer = "episodes" if body.get("layer") == "episode" else "facts"
        try:
            target = int(body.get("id"))
        except (TypeError, ValueError):
            self._send(400, {"error": "id must be integer"})
            return
        conn = connect(self.server.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                f"update {layer} set status = 'deleted' where id = ?", (target,)
            )
            conn.commit()
            if not cur.rowcount:
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"ok": True, "soft_deleted": target})
        finally:
            conn.close()

    def log_message(self, fmt: str, *args) -> None:
        """Suppress default access logs."""
        return


def serve(
    db_path: str,
    port: int = DEFAULT_PORT,
    token: str = "",
    index_path: str = "",
) -> ThreadingHTTPServer:
    """Create and bind the memory HTTP server.

    Args:
        db_path: Core database path.
        port: Local port.
        token: Optional shared token.
        index_path: Optional episode index path.

    Returns:
        Bound server (not started).
    """
    server = ThreadingHTTPServer(("127.0.0.1", port), MemoryHandler)
    ensure_columns(db_path)
    server.db_path = db_path
    server.token = token
    server.index_path = index_path
    return server


def main() -> int:
    """Run the service CLI.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="")
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--token", default=os.environ.get("DSH_MEMORY_TOKEN", ""))
    parser.add_argument("--index", default="")
    args = parser.parse_args()
    db_path = args.db
    index_path = args.index
    if args.data_dir:
        data_dir = Path(args.data_dir)
        db_path = str(data_dir / "memory.db")
        index_path = index_path or str(data_dir / "episodes.index")
    if not db_path:
        parser.error("--db or --data-dir is required")
    server = serve(db_path, args.port, args.token, index_path)
    print(f"memory listening on http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
