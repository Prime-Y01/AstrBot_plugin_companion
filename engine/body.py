# -*- coding: utf-8 -*-
"""Template-driven body: energy, an optional cycle module, getting sick.

All numbers come from ``templates/persona/body.json`` — the engine only knows
the mechanics:

* energy decays with waking hours, recovers with sleep and meals;
* an optional cycle module (off by default) can add a periodic penalty;
* sickness is a state machine with a duration, not a random tax;
* the character may refuse when it hurts too much or has no strength left.

State file ``rhythm/body.json`` keeps the shape the panel already reads.
"""

from __future__ import annotations

import random
import time
from datetime import datetime

from .store import Store
from .template import DEFAULTS

SLEEP_IDS = ("sleep", "nap")


def _spec(templates) -> dict:
    """Pick the body spec out of loaded templates.

    Args:
        templates: Result of :func:`engine.template.load`, or None.

    Returns:
        Body spec dict (never None).
    """
    if isinstance(templates, dict):
        spec = templates.get("body")
        if isinstance(spec, dict):
            return spec
    return DEFAULTS["body"]


def _num(value, default=0.0) -> float:
    """Coerce to float.

    Args:
        value: Raw value.
        default: Fallback.

    Returns:
        Float value.
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float) -> float:
    """Clamp into 0..1.

    Args:
        value: Raw value.

    Returns:
        Clamped float.
    """
    return max(0.0, min(1.0, value))


def load(store: Store, templates=None, now=None) -> dict:
    """Read body state, creating a sensible default when absent.

    Args:
        store: State store.
        templates: Loaded templates.
        now: Current timestamp.

    Returns:
        Body state dict.
    """
    now = time.time() if now is None else float(now)
    energy = _spec(templates).get("energy") or {}
    data = store.read("rhythm/body.json", {}) or {}
    if not isinstance(data, dict):
        data = {}
    if "energy" not in data:
        data["energy"] = _clamp(_num(energy.get("start"), 0.75))
    if "updated_at" not in data:
        data["updated_at"] = int(now)
    return data


def _cycle_view(data: dict, now: float, spec: dict) -> dict:
    """Compute the optional cycle module's contribution.

    Args:
        data: Body state (mutated with day/phase).
        now: Current timestamp.
        spec: Body spec.

    Returns:
        Dict with ``enabled``, ``day``, ``phase``, ``pain``, ``penalty``.
    """
    cycle = spec.get("cycle") or {}
    if not cycle.get("enabled"):
        data.pop("start", None)
        data.pop("length", None)
        data["day"] = 0
        data["phase"] = ""
        return {"enabled": False, "day": 0, "phase": "", "pain": 0.0, "penalty": 0.0}

    length = max(1, int(_num(cycle.get("length_days"), 28)))
    active = max(0, int(_num(cycle.get("active_days"), 0)))
    curve = [max(0.0, min(1.0, _num(x))) for x in (cycle.get("intensity_curve") or [])]
    start = data.get("start")
    if not isinstance(start, (int, float)):
        start = now  # 没有历史就从第 1 天开始
    try:
        day = int((datetime.fromtimestamp(now).date()
                   - datetime.fromtimestamp(start).date()).days) + 1
    except (OSError, OverflowError, ValueError):
        day = int(max(0.0, now - float(start)) // 86400) + 1
    if day > length:
        start = now
        day = 1
    data["start"] = int(start)
    data["length"] = length
    data["day"] = day
    if 1 <= day <= active and curve:
        pain = curve[min(len(curve) - 1, day - 1)]
        data["phase"] = "active"
        penalty = _num(cycle.get("energy_penalty"), 0.0)
    else:
        pain = 0.0
        data["phase"] = "normal"
        penalty = 0.0
    return {"enabled": True, "day": day, "phase": data["phase"], "pain": pain, "penalty": penalty}


def _active_sickness(data: dict, now: float) -> bool:
    """Report whether a sickness is still running.

    Args:
        data: Body state.
        now: Current timestamp.

    Returns:
        True when ``sick.until`` is in the future.
    """
    sick = data.get("sick")
    if not isinstance(sick, dict):
        return False
    try:
        return float(sick.get("until") or 0) > now
    except (TypeError, ValueError):
        return False


def advance(store: Store, now=None, templates=None, activity_id="", slot=None) -> dict:
    """Move energy forward for the elapsed time and the current activity.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.
        activity_id: Current activity id.
        slot: The schedule block currently running. Its ``_energy_per_hour``
        and ``_energy_on_enter`` values define what this activity does to
        energy; ids have no inherent meaning. Old templates without those
        fields keep the legacy rate behaviour as a compatibility fallback.

    Returns:
        Updated body state.
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    conf = spec.get("energy") or {}
    data = load(store, templates, now)

    last = _num(data.get("updated_at"), now)
    hours = max(0.0, min(24.0, (now - last) / 3600.0))
    prev_activity = str(data.get("last_activity") or "")
    energy = _clamp(_num(data.get("energy"), 0.75))

    custom_rate = slot.get("_energy_per_hour") if isinstance(slot, dict) else None
    if custom_rate is not None:
        # The user's own activity definition owns its effect on energy.
        energy += _num(custom_rate) * hours
        if activity_id != prev_activity:
            energy += _num(slot.get("_energy_on_enter"), 0.0)
    elif activity_id in SLEEP_IDS:
        energy += _num(conf.get("sleep_recover_per_hour"), 0.12) * hours
    else:
        energy -= _num(conf.get("decay_per_hour"), 0.06) * hours

    # Meals and naps pay once per activity change, not every heartbeat.
    if custom_rate is None and activity_id != prev_activity:
        if activity_id == "eat":
            energy += _num(conf.get("meal_recover"), 0.15)
        elif activity_id == "nap":
            energy += _num(conf.get("nap_recover"), 0.2)

    cycle = _cycle_view(data, now, spec)
    # The cycle penalty is a once-per-active-day energy hit, not a fee on every heartbeat.
    day_key = datetime.fromtimestamp(now).date().isoformat()
    if cycle["enabled"] and cycle["penalty"] and data.get("cycle_penalty_day") != day_key:
        energy -= cycle["penalty"]
        data["cycle_penalty_day"] = day_key
    elif not cycle["enabled"]:
        data.pop("cycle_penalty_day", None)

    pain = cycle["pain"]
    if _active_sickness(data, now):
        pain = max(pain, _num((spec.get("sick") or {}).get("pain_extra"), 0.2))
        cap = _num((spec.get("sick") or {}).get("energy_cap"), 0.35)
        energy = min(energy, cap)

    data["energy"] = round(_clamp(energy), 3)
    data["pain"] = round(_clamp(pain), 3)
    data["updated_at"] = int(now)
    data["last_activity"] = activity_id or prev_activity
    store.write("rhythm/body.json", data)
    return data


def on_message(store: Store, text, now=None, templates=None, rng=None) -> str:
    """Maybe start a sickness when the message mentions a trigger.

    Args:
        store: State store.
        text: Owner message.
        now: Current timestamp.
        templates: Loaded templates.
        rng: Optional ``random.Random`` for deterministic tests.

    Returns:
        ``"sick"`` when a sickness started, else "".
    """
    spec = _spec(templates)
    sick = spec.get("sick") or {}
    words = sick.get("trigger") or []
    body = str(text or "")
    if not words or not any(str(word) and str(word) in body for word in words):
        return ""
    now = time.time() if now is None else float(now)
    data = load(store, templates, now)
    if _active_sickness(data, now):
        return ""
    picker = rng or random
    if picker.random() > _num(sick.get("probability"), 0.0):
        return ""
    span = sick.get("duration_hours") or [12, 36]
    try:
        low, high = int(span[0]), int(span[1])
    except (TypeError, ValueError, IndexError):
        low, high = 12, 36
    hours = picker.randint(min(low, high), max(low, high))
    data["sick"] = {"since": int(now), "until": int(now + hours * 3600), "cause": body[:40]}
    store.write("rhythm/body.json", data)
    return "sick"


def is_low(store: Store, templates=None, now=None) -> bool:
    """Report whether energy is under the template's low threshold.

    Args:
        store: State store.
        templates: Loaded templates.
        now: Current timestamp.

    Returns:
        True when energy is low.
    """
    conf = _spec(templates).get("energy") or {}
    data = load(store, templates, now)
    return _num(data.get("energy"), 0.75) < _num(conf.get("low_threshold"), 0.25)


def can_refuse(store: Store, templates=None, now=None) -> bool:
    """Report whether the body is allowed to refuse right now.

    Args:
        store: State store.
        templates: Loaded templates.
        now: Current timestamp.

    Returns:
        True when pain or low energy crosses the configured threshold.
    """
    spec = _spec(templates)
    refuse = spec.get("refuse") or {}
    if not refuse.get("enabled", True):
        return False
    data = load(store, templates, now)
    pain = _num(data.get("pain"), 0.0)
    energy = _num(data.get("energy"), 0.75)
    return (
        pain >= _num(refuse.get("pain_threshold"), 0.6)
        or energy <= _num(refuse.get("energy_threshold"), 0.2)
    )
