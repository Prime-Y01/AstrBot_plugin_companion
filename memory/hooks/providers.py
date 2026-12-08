"""Explicit instance embedding providers; a cache-only instance never sends text."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from urllib.request import Request, urlopen


@lru_cache(maxsize=3)
def _vectors(path, modified):
    with Path(path).open(encoding='utf-8') as stream:
        return json.load(stream)


def semantic_index(db, config):
    from .semantic import FactSemanticIndex
    path = config.get('memory_embedding_cache') or os.environ.get('COMPANION_MEMORY_EMBED_CACHE')
    endpoint = config.get('memory_embedding_url')
    model = config.get('memory_embedding_model') or os.environ.get('COMPANION_MEMORY_EMBED_MODEL', 'BAAI/bge-m3')
    if not endpoint and not path:
        return None
    def cached(text):
        if not path:
            return None
        try:
            return _vectors(str(path), Path(path).stat().st_mtime_ns).get(text)
        except FileNotFoundError:
            return None
    def provide(text):
        body = json.dumps({'input': text, 'model': model}).encode()
        headers = {'Content-Type': 'application/json'}
        token = os.environ.get('COMPANION_MEMORY_EMBED_TOKEN') or config.get('memory_embedding_key')
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = Request(str(endpoint), data=body, headers=headers, method='POST')
        with urlopen(req, timeout=.55) as response:
            return json.load(response)['data'][0]['embedding']
    return FactSemanticIndex(db, provider=provide if endpoint else None, cache=cached if path else None, model_id=model, timeout_ms=500)
