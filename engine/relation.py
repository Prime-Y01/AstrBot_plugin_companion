# -*- coding: utf-8 -*-
"""Template-driven relationship: promises, broken promises, sulking, making up.

Mechanics live here; what counts as a promise, how long it lasts, how many
rounds a sulk may run and what counts as an apology all come from
``templates/persona/relation.json``.
"""

from __future__ import annotations

import time

from . import emotion
from .store import Store
from .template import DEFAULTS


def _spec(templates) -> dict:
    """Pick the relation spec out of loaded templates.

    Args:
        templates: Result of :func:`engine.template.load`, or None.

    Returns:
        Relation spec dict (never None).
    """
    if isinstance(templates, dict):
        spec = templates.get("relation")
        if isinstance(spec, dict):
            return spec
    return DEFAULTS["relation"]


def _state(store: Store) -> dict:
    """Read relation state.

    Args:
        store: State store.

    Returns:
        State dict with ``promises`` list, ``broken`` list and ``sulk`` mapping.
    """
    data = store.read("relation.json", {}) or {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("promises"), list):
        data["promises"] = []
    if not isinstance(data.get("broken"), list):
        data["broken"] = []
    if not isinstance(data.get("sulk"), dict):
        data["sulk"] = {"rounds": 0, "since": 0, "cause": ""}
    return data


def _match(spec_part: dict, text: str) -> bool:
    """Report whether any configured keyword appears in the text.

    Args:
        spec_part: A spec section with a ``match`` list.
        text: Message text.

    Returns:
        True when something matched.
    """
    return any(str(word) and str(word) in text for word in (spec_part.get("match") or []))


def observe(store: Store, text, now=None, templates=None) -> dict:
    """Update promises / sulk from one owner message.

    Args:
        store: State store.
        text: Owner message.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        Dict with ``promise`` (text when a new promise was recorded) and
        ``made_up`` (True when an apology cleared the sulk).
    """
    body = str(text or "").strip()
    if not body:
        return {"promise": "", "made_up": False}
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    data = _state(store)
    out = {"promise": "", "made_up": False}

    promise = spec.get("promise") or {}
    if _match(promise, body):
        try:
            hours = float(promise.get("default_hours") or 24)
        except (TypeError, ValueError):
            hours = 24.0
        max_open = int(promise.get("max_open") or 8)
        open_count = len([p for p in data["promises"] if not p.get("done")])
        if open_count < max_open:
            data["promises"].append({
                "text": body[:60],
                "created": int(now),
                "due": int(now + hours * 3600),
                "done": False,
            })
            out["promise"] = body[:60]

    makeup = spec.get("makeup") or {}
    if data["sulk"].get("rounds") and _match(makeup, body):
        data["sulk"] = {"rounds": 0, "since": int(now), "cause": ""}
        out["made_up"] = True

    store.write("relation.json", data)
    return out


def note_owner_message(store: Store, now=None, templates=None) -> str:
    """Count one sulk round; clear it after ``sulk.max_rounds``.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        ``"sulk"`` when still sulking, ``"over"`` when it just ended, else "".
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    sulk_spec = spec.get("sulk") or {}
    data = _state(store)
    sulk = data["sulk"]
    rounds = int(sulk.get("rounds") or 0)
    if rounds <= 0:
        return ""
    rounds += 1
    limit = max(1, int(sulk_spec.get("max_rounds") or 2))
    if rounds > limit:  # 允许冷 limit 轮，再多就必须下台阶
        data["sulk"] = {"rounds": 0, "since": int(now), "cause": ""}
        store.write("relation.json", data)
        return "over"
    sulk["rounds"] = rounds
    data["sulk"] = sulk
    store.write("relation.json", data)
    return "sulk"


def check_broken(store: Store, now=None, templates=None) -> list[str]:
    """Turn due promises into broken ones and apply the template's cost.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        List of broken promise texts.
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    broken_spec = spec.get("broken") or {}
    data = _state(store)
    broke: list[str] = []
    for item in data["promises"]:
        if item.get("done"):
            continue
        try:
            due = float(item.get("due") or 0)
        except (TypeError, ValueError):
            due = 0.0
        if due and now >= due:
            item["done"] = True
            item["broken_at"] = int(now)
            broke.append(str(item.get("text") or ""))
    if not broke:
        return []
    data["broken"] = (data["broken"] + [{"ts": int(now), "text": text} for text in broke])[-20:]
    try:
        delta = float(broken_spec.get("mood_delta") or 0.0)
    except (TypeError, ValueError):
        delta = 0.0
    if delta:
        mood = store.read("mood.json", {}) or {}
        try:
            value = float(mood.get("value"))
        except (TypeError, ValueError):
            value = 0.62
        value = max(0.0, min(1.0, value + delta))
        store.write("mood.json", {"value": round(value, 4), "baseline": 0.62, "ts": int(now)})
    effects = broken_spec.get("emotion") or {}
    if effects:
        emotion.bump(store, effects, now=now, templates=templates, cause="失约")
    sulk_spec = spec.get("sulk") or {}
    data["sulk"] = {
        "rounds": 1,
        "since": int(now),
        "cause": broke[0][:40],
        "max_rounds": int(sulk_spec.get("max_rounds") or 2),
    }
    store.write("relation.json", data)
    return broke


def sulk_active(store: Store) -> bool:
    """Report whether a sulk is running.

    Args:
        store: State store.

    Returns:
        True when ``sulk.rounds`` is positive.
    """
    return int(_state(store)["sulk"].get("rounds") or 0) > 0


def open_promises(store: Store, now=None) -> list[dict]:
    """List promises that are neither done nor broken.

    Args:
        store: State store.
        now: Current timestamp.

    Returns:
        List of promise dicts.
    """
    return [item for item in _state(store)["promises"] if not item.get("done")]
