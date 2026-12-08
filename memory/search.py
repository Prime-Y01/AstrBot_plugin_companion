"""Minimal BM25 search over the independent memory core."""

from __future__ import annotations

import argparse
import json
import re
import sys

try:
    import jieba
except ImportError:  # 没装 jieba 时降级为纯字符切分
    jieba = None

from .store import connect


def fts_query(tokens: str) -> str:
    """Quote tokens for a safe FTS5 MATCH query.

    Args:
        tokens: Space-separated token string.

    Returns:
        FTS5 query with each token quoted literally.
    """
    quoted = []
    for token in tokens.split():
        quoted.append('"' + token.replace('"', '""') + '"')
    return " ".join(quoted)

def tokenize(text: str) -> str:
    """Tokenize text the same way the migration did.

    Args:
        text: Query or content.

    Returns:
        Space-separated tokens.
    """
    if jieba is not None:
        tokens = [x for x in jieba.cut_for_search(text or "") if x.strip()]
    else:  # 没装 jieba：按非字切分 + 中文二元组
        tokens = [x for x in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", text or "") if x]
    for run in re.findall(r"[一-鿿]+", text or ""):
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return " ".join(dict.fromkeys(tokens))


def search(db_path: str, query: str, limit: int = 10) -> list[dict]:
    """Search facts and episodes by BM25.

    Args:
        db_path: Core database path.
        query: User query.
        limit: Maximum rows per layer.

    Returns:
        Ranked result dicts.
    """
    tokens = tokenize(query)
    if not tokens:
        return []
    match = fts_query(tokens)
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT 'fact' AS layer, f.id, f.content, bm25(facts_fts) AS score
            FROM facts_fts JOIN facts f ON f.id = facts_fts.fact_id
            WHERE facts_fts MATCH ? AND f.status != 'deleted'
            ORDER BY score LIMIT ?
            """,
            (match, limit),
        ).fetchall()
        rows += conn.execute(
            """
            SELECT 'episode' AS layer, e.id, e.content, bm25(episodes_fts) AS score
            FROM episodes_fts JOIN episodes e ON e.id = episodes_fts.episode_id
            WHERE episodes_fts MATCH ? AND e.status != 'deleted'
            ORDER BY score LIMIT ?
            """,
            (match, limit),
        ).fetchall()
        return [
            {
                "layer": r["layer"],
                "id": r["id"],
                "content": r["content"],
                "score": r["score"],
            }
            for r in sorted(rows, key=lambda r: r["score"])
        ]
    finally:
        conn.close()


def main() -> int:
    """Run the search CLI.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    print(
        json.dumps(
            search(args.db, args.query, args.limit), ensure_ascii=False, indent=1
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
