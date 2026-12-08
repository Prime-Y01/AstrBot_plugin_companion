# -*- coding: utf-8 -*-
"""Optional HTTP memory adapter — no database, no local store.

The package never ships a memory backend. If you run one (for example the
Companion memory service exposing ``recall`` / ``remember`` / ``forget``), point
this adapter at it and pass it to ``engine.memory.recall``::

    backend = HttpMemory("http://127.0.0.1:8790", timeout=3)
    memory.recall(store, "他答应过什么", backend=backend)

Every call is best-effort: a dead service returns ``[]`` (or ``False``) instead
of breaking a chat reply.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class HttpMemory:
    """Tiny JSON/HTTP client for an external memory service."""

    def __init__(self, base_url, timeout=3.0, transport=None):
        """Bind to a service.

        Args:
            base_url: Service root, e.g. ``http://127.0.0.1:8790``.
            timeout: Per-request timeout in seconds.
            transport: Optional callable for tests: ``(method, url, payload, timeout) -> dict``.
        """
        self.base_url = str(base_url or "").rstrip("/")
        self.timeout = max(0.5, float(timeout or 3.0))
        self._transport = transport

    def _post(self, path, payload):
        """POST JSON and return the decoded body.

        Args:
            path: Endpoint path, e.g. ``/recall``.
            payload: JSON-serializable request body.

        Returns:
            Decoded dict, or None on any failure.
        """
        url = self.base_url + path
        if self._transport is not None:
            try:
                data = self._transport("POST", url, payload, self.timeout)
            except Exception:  # noqa: BLE001 - memory must never break a reply
                return None
            return data if isinstance(data, dict) else None
        if not self.base_url.startswith(("http://", "https://")):
            return None
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request = urllib.request.Request(
                url, data=body, headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
        except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def recall(self, query, limit=3):
        """Return memory snippets for a query.

        Args:
            query: What to look for.
            limit: Maximum snippets.

        Returns:
            List of non-empty strings; empty on any failure.
        """
        data = self._post("/recall", {"query": str(query or ""), "limit": int(limit or 3)})
        if not data:
            return []
        rows = data.get("items")
        if rows is None:
            rows = data.get("results")
        if rows is None:
            rows = data.get("data")
        if isinstance(rows, str):
            rows = [rows]
        if not isinstance(rows, (list, tuple)):
            return []
        out = []
        for row in rows:
            if isinstance(row, dict):
                row = row.get("text") or row.get("content") or row.get("memory") or ""
            text = str(row).strip()
            if text:
                out.append(text)
        return out[: max(1, int(limit or 3))]

    def remember(self, text, kind=None):
        """Store one memory.

        Args:
            text: What to remember.
            kind: Optional category label.

        Returns:
            True when the service accepted it.
        """
        data = self._post("/remember", {"text": str(text or ""), "kind": kind or ""})
        return bool(data and data.get("ok", True))

    def forget(self, item_id):
        """Delete one memory.

        Args:
            item_id: Service-side id.

        Returns:
            True when the service accepted it.
        """
        data = self._post("/forget", {"id": str(item_id or "")})
        return bool(data and data.get("ok", True))
