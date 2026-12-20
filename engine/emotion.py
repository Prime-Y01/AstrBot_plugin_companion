# -*- coding: utf-8 -*-
"""Template-driven emotions: which feelings exist, how fast they fade, what moves them.

Everything here comes from ``templates/persona/emotion.json``. The engine only
knows mechanics: half-life decay toward a baseline, keyword triggers with a
short cooldown, and a soothe rule that pushes negative feelings down.

State file (``emotion/emotion.json``) keeps the shape the panel already reads::

    {"e": {"开心": {"i": 0.52, "t": 1796..., "cause": "被夸", "n": 2}}, "ts": ...}
"""

from __future__ import annotations

import math
import time
from datetime import datetime

from .store import Store
from .template import DEFAULTS

FLOOR = 0.02


def _spec(templates) -> dict:
    """Pick the emotion spec out of loaded templates.

    Args:
        templates: Result of :func:`engine.template.load`, or None.

    Returns:
        Emotion spec dict (never None).
    """
    if isinstance(templates, dict):
        spec = templates.get("emotion")
        if isinstance(spec, dict):
            return spec
    return DEFAULTS["emotion"]


def _clamp(value: float) -> float:
    """Clamp a value into 0..1.

    Args:
        value: Raw value.

    Returns:
        Clamped float.
    """
    return max(0.0, min(1.0, value))


def _half_life(spec: dict, item: dict) -> float:
    """Minutes of half-life for one emotion.

    Args:
        spec: Emotion spec.
        item: One entry of ``spec['emotions']``.

    Returns:
        Half-life in minutes (never below 0.5).
    """
    try:
        value = float(item.get("half_life_min") or spec.get("half_life_min") or 12)
    except (TypeError, ValueError):
        value = 12.0
    return max(0.5, value)


def _decayed(value: float, ts: float, now: float, half_life: float, baseline: float,
             to_baseline: bool) -> float:
    """Apply half-life decay to one intensity.

    Args:
        value: Current intensity.
        ts: Timestamp of that intensity.
        now: Current timestamp.
        half_life: Half-life in minutes.
        baseline: Value to decay toward when ``to_baseline`` is set.
        to_baseline: Whether to decay toward baseline instead of zero.

    Returns:
        New intensity.
    """
    dt = max(0.0, now - float(ts or now))
    factor = math.pow(0.5, dt / (half_life * 60.0))
    target = baseline if to_baseline else 0.0
    out = target + (value - target) * factor
    return 0.0 if out < FLOOR else _clamp(out)


def _load(store: Store) -> dict:
    """Read the emotion state file.

    Args:
        store: State store.

    Returns:
        State dict with an ``e`` mapping.
    """
    data = store.read("emotion/emotion.json", {}) or {}
    if not isinstance(data.get("e"), dict):
        data["e"] = {}
    if not isinstance(data.get("_cool"), dict):
        data["_cool"] = {}
    return data


def _ensure(data: dict, spec: dict, now: float) -> None:
    """Make sure every configured emotion has a state entry.

    Args:
        data: State dict (mutated).
        spec: Emotion spec.
        now: Current timestamp.
    """
    values = data["e"]
    for item in spec.get("emotions") or []:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        entry = values.get(name)
        if not isinstance(entry, dict):
            values[name] = {
                "i": _clamp(float(item.get("baseline") or 0.0)),
                "t": int(now),
                "cause": "",
                "n": 0,
            }


def decay(store: Store, now=None, templates=None) -> dict:
    """Fade every emotion toward its baseline.

    Args:
        store: State store.
        now: Current timestamp (defaults to ``time.time()``).
        templates: Loaded templates.

    Returns:
        The state mapping ``{"e": {...}}`` after decay.
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    to_baseline = bool(spec.get("decay_to_baseline", True))
    data = _load(store)
    _ensure(data, spec, now)
    lookup = {str(item.get("name") or ""): item for item in spec.get("emotions") or []}
    for name, entry in data["e"].items():
        if not isinstance(entry, dict):
            continue
        item = lookup.get(name) or {}
        baseline = _clamp(float(item.get("baseline") or 0.0))
        half_life = _half_life(spec, item)
        value = entry.get("i") or 0.0
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 0.0
        entry["i"] = round(_decayed(value, entry.get("t") or now, now, half_life,
                                     baseline, to_baseline), 3)
    data["ts"] = int(now)
    store.write("emotion/emotion.json", data)
    return data


def _apply(data: dict, effects: dict, now: float, cause: str, factor: float = 1.0) -> list[str]:
    """Apply one effect mapping.

    Args:
        data: State dict (mutated).
        effects: Mapping of emotion name to delta.
        now: Current timestamp.
        cause: Human readable cause stored with the entry.
        factor: Multiplier from the cooldown rule.

    Returns:
        Names that actually moved.
    """
    moved = []
    values = data["e"]
    for name, delta in (effects or {}).items():
        try:
            delta = float(delta) * factor
        except (TypeError, ValueError):
            continue
        entry = values.get(name)
        if not isinstance(entry, dict):
            entry = {"i": 0.0, "t": int(now), "cause": "", "n": 0}
        entry["i"] = round(_clamp(float(entry.get("i") or 0.0) + delta), 3)
        entry["t"] = int(now)
        entry["cause"] = cause or entry.get("cause") or ""
        entry["n"] = int(entry.get("n") or 0) + 1
        values[name] = entry
        moved.append(name)
    return moved


def bump(store: Store, effects: dict, now=None, templates=None, cause="") -> list[str]:
    """Apply an effect mapping directly (used by the relation layer).

    Args:
        store: State store.
        effects: Mapping of emotion name to delta.
        now: Current timestamp.
        templates: Loaded templates.
        cause: Label stored with the entry.

    Returns:
        Names that moved.
    """
    now = time.time() if now is None else float(now)
    data = decay(store, now, templates)
    moved = _apply(data, effects or {}, now, cause)
    data["ts"] = int(now)
    store.write("emotion/emotion.json", data)
    return moved


def observe(store: Store, text, now=None, templates=None, cause="") -> list[str]:
    """Let one message move the feelings described by the template.

    Triggers are matched by substring, in template order; a trigger that fired
    within ``cooldown.same_trigger_min`` is applied at reduced strength.
    Soothing keywords push the configured feelings down.

    Args:
        store: State store.
        text: The owner's message.
        now: Current timestamp (defaults to ``time.time()``).
        templates: Loaded templates.
        cause: Optional cause label; defaults to the trigger id.

    Returns:
        List of applied trigger ids (``"soothe"`` for the soothe rule).
    """
    body = str(text or "")
    if not body:
        return []
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    data = decay(store, now, templates)

    cool_cfg = spec.get("cooldown") or {}
    try:
        cool_min = float(cool_cfg.get("same_trigger_min") or 0)
    except (TypeError, ValueError):
        cool_min = 0.0
    try:
        cool_factor = float(cool_cfg.get("factor") if cool_cfg.get("factor") is not None else 1.0)
    except (TypeError, ValueError):
        cool_factor = 1.0

    applied: list[str] = []
    for trigger in spec.get("triggers") or []:
        if not isinstance(trigger, dict):
            continue
        words = trigger.get("match") or []
        if not any(str(word) and str(word) in body for word in words):
            continue
        tid = str(trigger.get("id") or "trigger")
        factor = 1.0
        last = data["_cool"].get(tid)
        if isinstance(last, (int, float)) and now - float(last) < cool_min * 60:
            factor = cool_factor
        moved = _apply(data, trigger.get("effects") or {}, now, cause or tid, factor)
        if not moved:
            continue
        data["_cool"][tid] = now
        applied.append(tid)

    soothe = spec.get("soothe") or {}
    if any(str(word) and str(word) in body for word in (soothe.get("match") or [])):
        if _apply(data, soothe.get("effects") or {}, now, cause or "soothe"):
            applied.append("soothe")

    data["ts"] = int(now)
    store.write("emotion/emotion.json", data)
    if applied:
        snapshot = {
            name: round(float(entry.get("i") or 0.0), 3)
            for name, entry in data["e"].items()
            if isinstance(entry, dict)
        }
        store.append_jsonl("emotion/shadow.jsonl", {
            "ts": int(now),
            "at": datetime.fromtimestamp(now).strftime("%H:%M"),
            "kind": "chat",
            "cause": cause or applied[0],
            "n": 1,
            "i": round(max(snapshot.values()) if snapshot else 0.0, 3),
            "e": snapshot,
            "would": "",
        })
    return applied


def current(store: Store, now=None, templates=None) -> dict:
    """Read emotions after applying decay (no trigger matching).

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        Mapping of emotion name to intensity.
    """
    data = decay(store, now, templates)
    return {
        name: round(float(entry.get("i") or 0.0), 3)
        for name, entry in data["e"].items()
        if isinstance(entry, dict)
    }
