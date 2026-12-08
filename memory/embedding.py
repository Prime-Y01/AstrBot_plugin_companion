"""Embedding client and cache for the independent memory core."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

"""嵌入默认关闭：没有配置就返回空向量，检索自动退回 BM25。

需要向量检索时，设置环境变量 ``COMPANION_MEMORY_CONFIG`` 指向一个 AstrBot
``cmd_config.json``（里面含 bge-m3 provider），并安装 faiss / numpy。
"""

CONFIG_PATH = Path(os.environ.get("COMPANION_MEMORY_CONFIG", "")) if os.environ.get("COMPANION_MEMORY_CONFIG") else None
CACHE_PATH = Path(os.environ.get("COMPANION_MEMORY_CACHE", "")) if os.environ.get("COMPANION_MEMORY_CACHE") else None
_CACHE: dict[str, list[float]] | None = None


def _config() -> dict:
    """Read the bge-m3 provider config.

    Returns:
        Provider dict.
    """
    if CONFIG_PATH is None or not CONFIG_PATH.is_file():
        return {}
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return next((p for p in cfg.get("provider", []) if p.get("id") == "siliconflow-bge-m3"), {})


def _load_cache() -> dict[str, list[float]]:
    """Load the embedding cache.

    Returns:
        Text-to-vector mapping.
    """
    global _CACHE
    if _CACHE is None:
        _CACHE = {}
        if CACHE_PATH is not None:
            try:
                _CACHE = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _CACHE = {}
    return _CACHE


def _save_cache() -> None:
    """Persist the embedding cache."""
    if CACHE_PATH is None:
        return
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(
        json.dumps(_load_cache(), ensure_ascii=False), encoding="utf-8"
    )


def embed(text: str) -> list[float]:
    """Return a bge-m3 embedding, using the local cache when possible.

    Args:
        text: Text to embed.

    Returns:
        Vector list.
    """
    cache = _load_cache()
    if text in cache:
        return cache[text]
    provider = _config()
    request = urllib.request.Request(
        provider["embedding_api_base"].rstrip("/") + "/embeddings",
        data=json.dumps({"model": provider["embedding_model"], "input": text}).encode(),
        headers={
            "Authorization": "Bearer " + provider["embedding_api_key"],
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        vector = json.loads(response.read())["data"][0]["embedding"]
    cache[text] = vector
    _save_cache()
    return vector
