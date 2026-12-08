"""Own FAISS index for memory episodes."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

try:
    import faiss
except ImportError:  # 没装 faiss 时向量检索整体停用
    faiss = None
try:
    import numpy as np
except ImportError:
    np = None

from .embedding import embed

INDEX_PATH = None
META_PATH = None
_LOCK = threading.Lock()


def build_from_legacy(db_path: str, legacy_index: str, out_path: str = "") -> dict:
    """Migrate episode vectors from the old livingmemory index.

    Args:
        db_path: Core database path.
        legacy_index: Legacy livingmemory.index path.
        out_path: Destination path; defaults to ``INDEX_PATH``.

    Returns:
        Build statistics.
    """
    source = faiss.read_index(legacy_index)
    source_ids = faiss.vector_to_array(source.id_map).tolist()
    source_set = set(int(i) for i in source_ids)
    positions = {int(external): pos for pos, external in enumerate(source_ids)}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = conn.execute("SELECT id FROM episodes ORDER BY id").fetchall()
    conn.close()
    ids = [int(row[0]) for row in rows if int(row[0]) in source_set]
    if not ids:
        raise RuntimeError("no matching episode vectors")

    first = np.asarray(
        source.index.reconstruct(int(positions[ids[0]])), dtype=np.float32
    )
    index = faiss.IndexIDMap(faiss.IndexFlatIP(first.size))
    vectors = []
    for episode_id in ids:
        vector = np.asarray(
            source.index.reconstruct(int(positions[episode_id])), dtype=np.float32
        )
        vector = vector.reshape(1, -1)
        faiss.normalize_L2(vector)
        vectors.append(vector[0])
    index.add_with_ids(np.vstack(vectors), np.asarray(ids, dtype=np.int64))
    target = Path(out_path) if out_path else INDEX_PATH
    if target is None:
        return {"ok": False, "reason": "no index path"}
    target.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(target))
    meta = {
        "vectors": len(ids),
        "missing": len([r for r in rows if int(r[0]) not in source_set]),
        "dimension": int(first.size),
        "ids_min": min(ids),
        "ids_max": max(ids),
    }
    if META_PATH is not None:
        META_PATH.write_text(
            json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    return meta


def build_from_db(db_path: str, path: str = "") -> dict:
    """Build an episode index from core episode content.

    Args:
        db_path: Core database path.
        path: Optional index path.

    Returns:
        Build statistics.
    """
    target = Path(path) if path else INDEX_PATH
    if target is None or faiss is None:
        return {"ok": False, "reason": "faiss unavailable"}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = conn.execute("SELECT id, content FROM episodes ORDER BY id").fetchall()
    conn.close()
    if not rows:
        raise RuntimeError("no episodes")
    vectors = []
    ids = []
    for episode_id, content in rows:
        vector = np.asarray(embed(content), dtype=np.float32).reshape(1, -1)
        faiss.normalize_L2(vector)
        vectors.append(vector[0])
        ids.append(int(episode_id))
    index = faiss.IndexIDMap(faiss.IndexFlatIP(vectors[0].size))
    index.add_with_ids(np.vstack(vectors), np.asarray(ids, dtype=np.int64))
    target.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(target))
    meta = {"vectors": len(ids), "dimension": int(vectors[0].size)}
    Path(str(target) + ".json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return meta


def load(path: str = "") -> faiss.Index:
    """Load the episode index.

    Args:
        path: Optional index path.

    Returns:
        FAISS index.
    """
    target = Path(path) if path else INDEX_PATH
    if target is None or faiss is None:
        return None
    return faiss.read_index(str(target))


def append_episode(episode_id: int, content: str, path: str = "") -> bool:
    """Embed and append one new episode to the index.

    Args:
        episode_id: Episode id.
        content: Episode text.
        path: Optional index path.

    Returns:
        True when the vector was appended; False when it already exists.
    """
    target = Path(path) if path else INDEX_PATH
    if target is None or faiss is None:
        return False
    with _LOCK:
        index = faiss.read_index(str(target))
        ids = set(int(i) for i in faiss.vector_to_array(index.id_map).tolist())
        if episode_id in ids:
            return False
        vector = np.asarray(embed(content), dtype=np.float32).reshape(1, -1)
        faiss.normalize_L2(vector)
        index.add_with_ids(vector, np.asarray([episode_id], dtype=np.int64))
        faiss.write_index(index, str(target))
    if META_PATH is not None:
        try:
            meta = json.loads(META_PATH.read_text(encoding="utf-8"))
            meta["vectors"] = int(index.ntotal)
            META_PATH.write_text(
                json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except (OSError, ValueError):
            pass
    return True
