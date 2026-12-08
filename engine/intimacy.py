# -*- coding: utf-8 -*-
"""Optional intimacy tone module — off by default, private chat only.

What it does: when enabled, in a **private chat with the owner**, it appends one
short sentence telling the model that the tone may be closer, while forbidding it
from steering the conversation anywhere new. It never contains numbers, never
contains the owner's text, and never appears in group chats, the panel, logs or
the exported memory.

What it does not do: it does not change what the bot is willing to discuss, does
not bypass any platform/model rule, and does not initiate.
"""

from __future__ import annotations

import time

from .store import Store

STATE_FILE = "intimacy.json"

# Only qualitative levels; no raw numbers ever leave this module.
LEVELS = (
    (0.75, "（他这话是私下说的。你可以更亲近一些，但跟着他的分寸走，不主动往别的方向引。）"),
    (0.45, "（他这话是私下说的。语气可以再亲近一点，但不要主动引到别处。）"),
    (0.0, "（他这话是私下说的。可以亲近一点，跟着他的话走就好。）"),
)


def _state(store: Store) -> dict:
    """Read the private intimacy state.

    Args:
        store: State store.

    Returns:
        Dict with ``desire`` and ``sensitivity`` in 0..1.
    """
    data = store.read(STATE_FILE, {}) or {}
    if not isinstance(data, dict):
        data = {}
    for key in ("desire", "sensitivity"):
        try:
            data[key] = max(0.0, min(1.0, float(data.get(key) or 0.0)))
        except (TypeError, ValueError):
            data[key] = 0.0
    return data


def bump(store: Store, desire=0.0, sensitivity=0.0, now=None) -> dict:
    """Nudge the private state; called by whoever owns the relationship logic.

    Args:
        store: State store.
        desire: Delta for desire.
        sensitivity: Delta for sensitivity.
        now: Current timestamp.

    Returns:
        Updated state.
    """
    now = time.time() if now is None else float(now)
    data = _state(store)
    data["desire"] = round(max(0.0, min(1.0, data["desire"] + float(desire))), 3)
    data["sensitivity"] = round(max(0.0, min(1.0, data["sensitivity"] + float(sensitivity))), 3)
    data["updated_at"] = int(now)
    store.write(STATE_FILE, data)
    return data


def tone_hint(store: Store, enabled: bool, is_owner: bool, is_private: bool,
              text: str = "") -> str:
    """Return the optional tone line for this request.

    Args:
        store: State store.
        enabled: The intimacy module switch.
        is_owner: Whether the sender is the owner.
        is_private: Whether this is a private chat.
        text: The incoming message (only used to check it is non-empty).

    Returns:
        One short parenthetical sentence, or empty when any gate fails.
    """
    if not enabled or not is_owner or not is_private:
        return ""
    if not str(text or "").strip():
        return ""
    level = _state(store)["desire"]
    for threshold, line in LEVELS:
        if level >= threshold:
            return line
    return ""


def clear(store: Store) -> None:
    """Reset the private state.

    Args:
        store: State store.
    """
    store.write(STATE_FILE, {"desire": 0.0, "sensitivity": 0.0, "updated_at": 0})
