"""Owner-scoped automatic memory hooks for an embedded Companion core."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import datetime

from .atoms import AtomStore
from .statements import first_statement


class MemoryHooks:
    """Bind one instance's initialized database, trusted owner ID and config."""

    def __init__(self, db_path, owner_id, config):
        self.store = AtomStore(db_path)
        self.owner = str(owner_id or '').strip()
        self.config = config

    def _text(self, event):
        if self.config.get('memory_enabled', False) is not True or not self.owner:
            return ''
        if not event.is_private_chat() or str(event.get_sender_id()) != self.owner:
            return ''
        text = (event.get_message_str() or '').strip()
        return '' if text.startswith('/') else text

    async def recall(self, event, req) -> str:
        """Append one temporary, budgeted atom block; return its text or ''."""
        try:
            query = self._text(event)
            # Keep the published config key; the value counts Unicode characters.
            budget = min(800, int(self.config.get('memory_budget_tokens', 256)))
            if not query or budget <= 0:
                return ''
            score = float(self.config.get('memory_min_score', 0.15))
            rows = await asyncio.wait_for(
                asyncio.to_thread(self.store.recall, query, score), timeout=0.72
            )
            block = '相关记忆（历史记录）'
            initial = block
            for row in rows[:3]:
                when = datetime.fromtimestamp(row['ts']).astimezone().strftime('%Y-%m-%d %H:%M') if row['ts'] else '时间未知'
                source = str(row['source'] or '来源未知').splitlines()[0][:32]
                prefix = f'\n#{row["id"]} [{source} · {when}] '
                remaining = budget - len(block) - len(prefix)
                if remaining <= 0:
                    break
                text = ' '.join(row['text'].split())[:remaining]
                if text:
                    block += prefix + text
            if block == initial:
                return ''
            from astrbot.core.agent.message import TextPart
            req.extra_user_content_parts.append(TextPart(text=block).mark_as_temp())
            return block
        except Exception:
            return ''

    async def remember(self, event, resp) -> int | None:
        """Record one explicit owner statement after a completed assistant reply."""
        try:
            text = self._text(event)
            if not text or not str(getattr(resp, 'completion_text', '') or '').strip():
                return None
            msg = event.message_obj
            msg_id = str(getattr(msg, 'message_id', '') or '').strip()
            origin = str(event.unified_msg_origin or '').strip()
            if not msg_id or not origin:
                return None
            atom = first_statement(text)
            if not atom:
                return None
            key = hashlib.sha256(json.dumps([origin, msg_id]).encode()).hexdigest()
            stamp = float(getattr(msg, 'timestamp', None) or time.time())
            return await asyncio.to_thread(self.store.remember, atom, key, stamp)
        except Exception:
            return None

    async def forget(self, atom_id, undo=False) -> bool:
        """Soft-delete or restore an atom in this instance. Caller authenticates admins."""
        if self.config.get('memory_enabled', False) is not True:
            return False
        try:
            return await asyncio.to_thread(self.store.forget, atom_id, undo=undo)
        except Exception:
            return False
