"""HTTP client for the independent memory service."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request


class MemoryClient:
    """Small client used by AstrBot, identity, and tools."""

    def __init__(self, base_url: str = "http://127.0.0.1:6195", token: str = ""):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        """Send one JSON request.

        Args:
            method: HTTP method.
            path: Path and query.
            body: Optional JSON body.

        Returns:
            Decoded response.
        """
        data = (
            json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        )
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["X-DSH-Token"] = self.token
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method, headers=headers
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def health(self) -> dict:
        """Return service health/counts.

        Returns:
            Health payload.
        """
        return self._request("GET", "/health")

    def search(self, query: str, limit: int = 3) -> list[dict]:
        """Search episodes.

        Args:
            query: Query text.
            limit: Result count.

        Returns:
            Ranked results.
        """
        path = "/search?" + urllib.parse.urlencode({"q": query, "limit": limit})
        return self._request("GET", path).get("results", [])

    def ingest(
        self,
        facts: list[dict] | None = None,
        episodes: list[dict] | None = None,
        chapters: list[dict] | None = None,
        relations: list[dict] | None = None,
        skills: list[dict] | None = None,
        gaps: list[dict] | None = None,
    ) -> dict:
        """Write memory layers.

        Args:
            facts: Fact rows.
            episodes: Episode rows.
            chapters: Chapter rows.
            relations: Relation rows.
            skills: Skill rows.
            gaps: Gap rows.

        Returns:
            Ingest result.
        """
        return self._request(
            "POST",
            "/ingest",
            {
                "facts": facts or [],
                "episodes": episodes or [],
                "chapters": chapters or [],
                "relations": relations or [],
                "skills": skills or [],
                "gaps": gaps or [],
            },
        )

    def delete(self, target: int, layer: str = "fact") -> dict:
        """Soft-delete one item.

        Args:
            target: Fact or episode id.
            layer: ``fact`` or ``episode``.

        Returns:
            Delete result.
        """
        return self._request("POST", "/delete", {"id": target, "layer": layer})
