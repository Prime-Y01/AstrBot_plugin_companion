# -*- coding: utf-8 -*-
"""Short state hint injected before a reply.

The rule is: **facts, never scripts.** We only tell the model what is true right
now (where the character is, how tired, what mood, whether a promise was broken)
in a few words, so its own persona prompt decides how to say it. No fixed lines,
no numbers, no private values.
"""

from __future__ import annotations

import time

from . import relation
from .store import Store
from .template import DEFAULTS, hint_tiers

# Built-in fallbacks; the effective tables come from templates.body.energy_hint
# and templates.emotion.mood_hint.
ENERGY_WORDS = tuple((row["threshold"], row["word"])
                     for row in DEFAULTS["body"]["energy_hint"]["tiers"])
MOOD_WORDS = tuple((row["threshold"], row["word"])
                   for row in DEFAULTS["emotion"]["mood_hint"]["tiers"])


def _word(value: float, table) -> str:
    """Pick a qualitative word for a 0..1 value.

    Args:
        value: Normalised value.
        table: Pairs of ``(threshold, word)``, high to low.

    Returns:
        Matching word.
    """
    for threshold, word in table:
        if value >= threshold:
            return word
    return table[-1][1]


def _activity(store: Store) -> str:
    """Current activity label without the place prefix.

    Args:
        store: State store.

    Returns:
        Label like ``看番``, or empty.
    """
    state = store.read("rhythm/state.json", {}) or {}
    activity = state.get("activity") if isinstance(state.get("activity"), dict) else {}
    return str(activity.get("label") or "").strip()[:12]


def _energy(store: Store) -> float | None:
    """Current energy.

    Args:
        store: State store.

    Returns:
        Energy 0..1 or None when unknown.
    """
    body = store.read("rhythm/body.json", {}) or {}
    try:
        return max(0.0, min(1.0, float(body.get("energy"))))
    except (TypeError, ValueError):
        return None


def _mood(store: Store) -> float | None:
    """Current mood value.

    Args:
        store: State store.

    Returns:
        Mood 0..1 or None when unknown.
    """
    mood = store.read("mood.json", {}) or {}
    try:
        return max(0.0, min(1.0, float(mood.get("value"))))
    except (TypeError, ValueError):
        return None


def _top_emotion(store: Store) -> str:
    """Strongest non-trivial emotion name.

    Args:
        store: State store.

    Returns:
        Emotion name, or empty when nothing stands out.
    """
    data = store.read("emotion/emotion.json", {}) or {}
    values = data.get("e") if isinstance(data.get("e"), dict) else {}
    best_name, best_value = "", 0.0
    for name, entry in values.items():
        if not isinstance(entry, dict):
            continue
        try:
            value = float(entry.get("i") or 0)
        except (TypeError, ValueError):
            continue
        if value > best_value:
            best_name, best_value = str(name), value
    return best_name if best_value >= 0.35 else ""


def state_hint(store: Store, modules=None, now=None, templates=None) -> str:
    """Build one short line describing the character's current state.

    Args:
        store: State store.
        modules: Module switches; a disabled module contributes nothing.
        now: Current timestamp.
        templates: Loaded persona templates; the energy/mood wording and
            thresholds come from ``body.energy_hint`` and ``emotion.mood_hint``.

    Returns:
        A single line like ``（此刻：在客厅看番；有点累；刚才被夸，还有点开心）``,
        or an empty string when there is nothing to say.
    """
    mods = modules if isinstance(modules, dict) else {}
    energy_words = hint_tiers(templates, "body", "energy_hint")
    mood_words = hint_tiers(templates, "emotion", "mood_hint")
    parts: list[str] = []
    activity = _activity(store)
    if activity:
        parts.append(activity)
    if mods.get("body", True):
        energy = _energy(store)
        if energy is not None:
            parts.append(_word(energy, energy_words))
    if mods.get("emotion", True):
        mood = _mood(store)
        if mood is not None:
            parts.append(_word(mood, mood_words))
        emotion = _top_emotion(store)
        if emotion:
            parts.append("还有点" + emotion)
    if mods.get("relation", True):
        try:
            if relation.sulk_active(store):
                parts.append("心里还有点别扭")
        except Exception:  # noqa: BLE001 - hint must never break a reply
            pass
    if not parts:
        return ""
    return "（角色此刻的状态，仅供参考：%s。）" % "；".join(parts)


def apply(req, hint: str) -> str:
    """Attach a temporary state hint to the current request.

    Args:
        req: AstrBot ``ProviderRequest`` with extra user content parts.
        hint: Text from :func:`state_hint`.

    Returns:
        The attached hint, or an empty string if it could not be attached.
    """
    if not hint:
        return ""
    # Appending to system_prompt on every turn invalidates the prompt cache,
    # so the hint rides along as a temporary user-content part instead.
    try:
        from astrbot.core.agent.message import TextPart

        parts = getattr(req, "extra_user_content_parts", None)
        if parts is None:
            parts = []
            req.extra_user_content_parts = parts
        parts.append(TextPart(text=hint).mark_as_temp())
        return hint
    except Exception:  # noqa: BLE001 - hint must never break a reply
        return ""
