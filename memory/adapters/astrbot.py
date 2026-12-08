"""Thin AstrBot adapter for the independent memory service.

This module never opens a database and never imports the live memory plugin. It
only maps an AstrBot event/query to the local HTTP client.
"""

from __future__ import annotations

from typing import Any

from ..client import MemoryClient


class AstrBotMemoryAdapter:
    """Adapter used by the plugin during shadow read or future cutover."""

    def __init__(self, client: MemoryClient | None = None):
        self.client = client or MemoryClient()

    @staticmethod
    def session_id(event: Any) -> str:
        """Return the unified message origin for an event.

        Args:
            event: AstrBot event-like object.

        Returns:
            Session id or empty string.
        """
        getter = getattr(event, "unified_msg_origin", "")
        return str(getter or "")

    def search(self, query: str, limit: int = 3) -> list[dict]:
        """Search core memory for a query.

        Args:
            query: Query text.
            limit: Result count.

        Returns:
            Ranked results.
        """
        return self.client.search(query, limit)

    def remember_episode(
        self,
        content: str,
        day: str | None = None,
        topic: str | None = None,
        importance: float = 0.5,
        metadata: dict | None = None,
    ) -> dict:
        """Write one episode through the core API.

        Args:
            content: Episode text.
            day: Local date.
            topic: Primary topic.
            importance: Importance score.
            metadata: Extra metadata.

        Returns:
            Ingest result.
        """
        return self.client.ingest(
            episodes=[
                {
                    "content": content,
                    "day": day,
                    "topic": topic,
                    "importance": importance,
                    "metadata": metadata or {},
                }
            ]
        )
