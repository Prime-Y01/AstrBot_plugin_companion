# -*- coding: utf-8 -*-
"""Optional intimacy tone module — off by default, private owner chat only.

What it does: when enabled, in a **private chat with the owner**, and only when
his own message is affectionate (or is already inside that register), it appends
one short sentence telling the model the tone may be closer while forbidding it
from steering the conversation anywhere new. It never contains numbers, never
contains his text, and never appears in group chats, the panel, logs or the
exported memory.

Two gates beyond the switch:

* ``sensitivity`` decides how close the wording may go; ``desire`` alone does not
  escalate anything.
* A withdrawal cue (``不要`` / ``别`` / ``停`` …) immediately cancels the hint and
  resets the state.

What it does not do: it does not change what the bot is willing to discuss, does
not bypass any platform/model rule, and does not initiate.
"""

from __future__ import annotations

import time

from .store import Store

STATE_FILE = "intimacy.json"

# Words that mean "he is already in an affectionate register". Neutral topics
# (在吗 / 吃了吗 / 今天干嘛) must not trigger the module.
CUE_WORDS = ("想你", "想抱", "抱抱", "贴贴", "亲亲", "喜欢你", "爱你", "想你陪", "靠近你")
WITHDRAW_WORDS = ("不要", "别碰", "别这样", "停一下", "不想", "算了")

# Only qualitative wording; no raw numbers ever leave this module.
LEVELS = (
    (0.70, "（他这话是私下说的，而且很亲近。你可以回应得更近一些，但仍然跟着他的分寸走，不主动往别的方向引。）"),
    (0.40, "（他这话是私下说的。语气可以再亲近一点，但不要主动引到别处。）"),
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
    """Nudge the private state.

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


def clear(store: Store) -> None:
    """Reset the private state (used when he clearly pulls back).

    Args:
        store: State store.
    """
    store.write(STATE_FILE, {"desire": 0.0, "sensitivity": 0.0, "updated_at": 0})


def _effective(desire: float, sensitivity: float) -> float:
    """Combine desire and sensitivity into the expression level.

    Sensitivity is what decides whether closeness may show; desire alone is not
    enough. With sensitivity 0 the level stays at half of desire, so the module
    does not escalate by itself.

    Args:
        desire: Stored desire 0..1.
        sensitivity: Stored sensitivity 0..1.

    Returns:
        Expression level 0..1.
    """
    return max(0.0, min(1.0, desire * (0.5 + 0.5 * sensitivity)))


def has_cue(text: str) -> bool:
    """Report whether the message is already affectionate.

    Args:
        text: Incoming message.

    Returns:
        True when a cue word appears.
    """
    body = str(text or "")
    return any(word in body for word in CUE_WORDS)


def wants_stop(text: str) -> bool:
    """Report whether the message withdraws consent.

    Args:
        text: Incoming message.

    Returns:
        True when a withdrawal word appears.
    """
    body = str(text or "")
    return any(word in body for word in WITHDRAW_WORDS)


def observe(store: Store, enabled: bool, is_owner: bool, is_private: bool,
            text: str, now=None) -> bool:
    """Update the private state from one private owner message.

    This is the production update entry (not only tests): affection raises the
    state slowly, an explicit withdrawal resets it. Group chats and strangers
    never touch the state.

    Args:
        store: State store.
        enabled: The intimacy module switch.
        is_owner: Whether the sender was verified as the owner.
        is_private: Whether this is a private chat.
        text: Incoming message.
        now: Current timestamp.

    Returns:
        True when the state was touched.
    """
    if not enabled or not is_owner or not is_private:
        return False
    body = str(text or "").strip()
    if not body:
        return False
    if wants_stop(body):
        clear(store)
        return True
    if has_cue(body):
        bump(store, desire=0.05, sensitivity=0.03, now=now)
        return True
    return False


def tone_hint(store: Store, enabled: bool, is_owner: bool, is_private: bool,
              text: str = "") -> str:
    """Return the optional tone line for this request.

    Gates, in order: switch, owner, private chat, non-empty message, no
    withdrawal cue, and the message must already be affectionate.

    Args:
        store: State store.
        enabled: The intimacy module switch.
        is_owner: Whether the sender was verified as the owner.
        is_private: Whether this is a private chat.
        text: The incoming message.

    Returns:
        One short parenthetical sentence, or empty when any gate fails.
    """
    if not enabled or not is_owner or not is_private:
        return ""
    body = str(text or "").strip()
    if not body or wants_stop(body) or not has_cue(body):
        return ""
    data = _state(store)
    level = _effective(data["desire"], data["sensitivity"])
    for threshold, line in LEVELS:
        if level >= threshold:
            return line
    return ""
