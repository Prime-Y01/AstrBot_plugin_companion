# -*- coding: utf-8 -*-
"""Semantic retrieval plumbing: 49 synthetic facts, cache-only embeddings.

This is not a claim about BGE-M3 quality. It builds a deterministic local
embedding (hashed character bigrams) for 49 synthetic facts and their queries,
puts them in the embedding cache the hooks support, and checks that the semantic
path retrieves the right fact. It proves the wiring (cache -> index -> recall),
not the model.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from memory.core import Core
from memory.hooks.atoms import AtomStore

DIM = 256
NOUNS = [
    "蓝鲸", "红杉", "青铜", "紫藤", "白鹭", "黑曜", "青梅", "赤壁", "银砂", "碧潭",
    "苍梧", "黛山", "朱砂", "墨玉", "黛瓦", "青瓷", "碧螺", "紫檀", "白桦", "金桂",
    "墨兰", "苍鹭", "绯樱", "黛蓝", "玄鸟", "青鸾", "白鹿", "赤狐", "苍鹰", "墨竹",
    "青灯", "紫电", "白玉", "黑石", "青石", "赤珠", "碧玺", "蓝田", "绯红", "玄铁",
    "云杉", "雪松", "风铃", "雨竹", "雾莲", "星河", "露荷", "霜叶", "月桂",
]


def embed(text: str) -> list[float]:
    """Deterministic hashed character-bigram embedding.

    Args:
        text: Input text.

    Returns:
        L2-normalised vector of length ``DIM``.
    """
    vec = [0.0] * DIM
    for i in range(len(text) - 1):
        gram = text[i:i + 2]
        bucket = int(hashlib.sha256(gram.encode("utf-8")).hexdigest(), 16) % DIM
        vec[bucket] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


FACTS = [f"第{i + 1}条：我的暗号是{n}，请记下来" for i, n in enumerate(NOUNS)]
QUERIES = [f"{n}是什么" for n in NOUNS]


class SemanticRecallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_sem_"))
        self.core = Core(self.tmp / "memory", demo=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cache_path(self) -> Path:
        cache = {}
        for text in FACTS + QUERIES:
            cache[text] = embed(text)
        path = self.tmp / "embed_cache.json"
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        return path

    def test_semantic_retrieval_hits_at_least_48(self):
        cache = self._cache_path()
        store = AtomStore(
            str(self.core.db_path),
            {
                "memory_embedding_cache": str(cache),
                "memory_embedding_url": "",
                "memory_semantic_min_score": 0.55,
            },
        )
        self.assertIsNotNone(store.semantic, "缓存存在时应启用语义索引")
        for i, fact in enumerate(FACTS):
            self.assertIsNotNone(store.remember(fact, f"k{i}", 1700000000 + i))

        hits = 0
        for i, query in enumerate(QUERIES):
            rows = store.recall(query, 0.15, limit=3)
            texts = [row["text"] for row in rows]
            if any(NOUNS[i] in text for text in texts):
                hits += 1
        self.assertGreaterEqual(hits, 48, f"语义命中 {hits}/49")

    def test_no_cache_no_endpoint_means_lexical_only(self):
        store = AtomStore(str(self.core.db_path), {"memory_enabled": True})
        self.assertIsNone(store.semantic, "没配缓存也没配地址时应静默关闭语义")

    def test_backfill_indexes_existing_rows(self):
        cache = self._cache_path()
        config = {"memory_embedding_cache": str(cache), "memory_embedding_url": ""}
        plain = AtomStore(str(self.core.db_path), {})
        for i, fact in enumerate(FACTS[:5]):
            plain.remember(fact, f"b{i}", 1700000000 + i)

        store = AtomStore(str(self.core.db_path), config)
        self.assertIsNotNone(store.semantic)
        result = store.semantic.backfill(batch_size=16)
        self.assertEqual("ok", result.get("outcome"))
        self.assertGreaterEqual(int(result.get("indexed") or 0), 5)


if __name__ == "__main__":
    unittest.main()
