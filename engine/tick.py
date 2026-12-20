# -*- coding: utf-8 -*-
"""Time-based state transitions for the portable engine."""
from __future__ import annotations

from datetime import datetime

from . import body, emotion, hobbies, relation
from . import clock as time
from .store import Store
from .template import DEFAULTS, mood_config


def _minute(text):
    """Parse ``HH:MM`` to a minute of day, or None when invalid."""
    try:
        hour, minute = (int(part) for part in str(text).split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        return hour * 60 + minute
    except (ValueError, TypeError):
        return None


def _number(value, default=0.0):
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _schedule_items(templates):
    """Return the user's activity blocks, independent of any human preset.

    Each block is a copy of the configured item plus the parsed start minute
    (``_minute``) and normalized optional fields. Invalid or missing schedules
    fall back to the packaged preset so a bad override never stops the clock.
    """
    raw = None
    if isinstance(templates, dict):
        spec = templates.get("body")
        if isinstance(spec, dict) and isinstance(spec.get("schedule"), dict):
            raw = spec["schedule"].get("items")
    if raw is None:
        raw = DEFAULTS["body"]["schedule"]["items"]
    blocks = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        start = _minute(item.get("start"))
        aid = str(item.get("id") or "").strip()
        label = str(item.get("label") or aid).strip()
        if start is None or not aid or not label:
            continue
        block = dict(item)
        block["_minute"] = start
        block["_location"] = str(item.get("location") or "室内").strip() or "室内"
        block["_away"] = bool(item.get("away"))
        # None means "legacy item that predates custom energy rates".
        block["_energy_per_hour"] = (
            _number(item.get("energy_per_hour")) if item.get("energy_per_hour") is not None else None
        )
        block["_energy_on_enter"] = (
            _number(item.get("energy_on_enter")) if item.get("energy_on_enter") is not None else None
        )
        blocks.append(block)
    blocks.sort(key=lambda row: row["_minute"])
    if not blocks:
        if raw is DEFAULTS["body"]["schedule"]["items"]:
            raise RuntimeError("packaged schedule is invalid")
        return _schedule_items(None)
    return blocks


def _locate(now, templates=None):
    """Return the active block dict and seconds left until the next block.

    The timetable is cyclic: the last block runs until the first block's start
    time on the next day. Labels, places, identifiers and energy rates all come
    from the block itself; no identifier has built-in human behaviour.
    """
    stamp = datetime.fromtimestamp(now)
    minute = stamp.hour * 60 + stamp.minute + (stamp.second + stamp.microsecond / 1e6) / 60
    blocks = _schedule_items(templates)
    index = len(blocks) - 1
    for i, block in enumerate(blocks):
        if block["_minute"] <= minute:
            index = i
        else:
            break
    block = blocks[index]
    start = block["_minute"]
    next_start = blocks[(index + 1) % len(blocks)]["_minute"]
    length = (next_start - start) % 1440 if len(blocks) > 1 else 1440
    if length == 0:
        length = 1440
    elapsed = minute - start if minute >= start else minute + 1440 - start
    # Guard against a clock jumping back over a boundary since the caller ticked.
    while elapsed >= length:
        index = (index + 1) % len(blocks)
        block = blocks[index]
        start = block["_minute"]
        next_start = blocks[(index + 1) % len(blocks)]["_minute"]
        length = (next_start - start) % 1440 if len(blocks) > 1 else 1440
        elapsed -= length
    remaining = max(1, round((length - elapsed) * 60))
    return block, remaining


def _next_activity(now, templates=None):
    """Return (id, label, seconds left) for the timetable block at local time."""
    block, remaining = _locate(now, templates)
    return block["id"], block["label"], remaining


def _room_for(block):
    """Build the panel location from the block's own location/away fields."""
    place_name = str(block.get("_location") or "室内")
    if block.get("_away"):
        return {
            "place": {"id": "outside", "name": place_name, "kind": "outdoor", "district": ""},
            "room": {"id": "outside", "name": place_name, "together": False},
        }
    return {
        "place": {"id": "home", "name": "家", "kind": "home", "district": ""},
        "room": {"id": "indoor", "name": place_name, "together": False},
    }


def tick(store: Store, now=None, templates=None, modules=None):
    """Advance the world one step; also fade emotions per template."""
    now = time.time() if now is None else float(now)
    mods = modules if isinstance(modules, dict) else {}
    if mods.get("emotion", True):
        try:
            emotion.decay(store, now, templates)
        except Exception:  # noqa: BLE001 - emotions must never stop the world
            pass
    state = store.read("rhythm/state.json", {}) or {}
    activity = state.get("activity") if isinstance(state.get("activity"), dict) else {}
    expected = activity.get("expected_end")
    hobbies.account_activity(store, state, now, templates, mods)
    state["_tick_at"] = max(float(state.get("_tick_at") or now), now)
    changed = False
    block, duration = _locate(now, templates)
    new_id, new_label = block["id"], block["label"]
    plan_end = int(round(now + duration))
    old = activity.get("id") or "idle"
    same_plan = (
        old == new_id
        and activity.get("label") == new_label
        and expected is not None
        and abs(float(expected) - plan_end) <= 2
    )
    if not same_plan:
        history = state.get("history") if isinstance(state.get("history"), list) else []
        if old != new_id:
            history = history[-48:] + [{"id": old, "to": int(now)}]
        state["activity"] = {
            "id": new_id,
            "label": new_label,
            "started": int(activity.get("started") or now) if old == new_id else int(now),
            "expected_end": plan_end,
            "with_owner": False,
            "deep": False,
        }
        state["history"] = history
        state["updated_at"] = int(now)
        store.write("rhythm/state.json", state)
        room = _room_for(block)
        now_data = store.read("now.json", {}) or {}
        now_data.update({"place": room["place"], "room": room["room"], "updated_at": int(now)})
        store.write("now.json", now_data)
        store.append_jsonl("timeline/%s.jsonl" % datetime.fromtimestamp(now).strftime("%Y-%m-%d"), {
            "ts": int(now),
            "kind": "rhythm",
            "text": "%s -> %s" % (old, new_id),
        })
        changed = True
    store.write("rhythm/state.json", state)

    mood = store.read("mood.json", {}) or {}
    value = mood.get("value")
    ts = mood.get("ts")
    try:
        value = float(value)
        ts = float(ts)
    except (TypeError, ValueError):
        value = None
    if value is not None and ts:
        settings = mood_config(templates)
        baseline = settings["baseline"]
        half_life = settings["half_life_hours"]
        hours = max(0.0, now - ts) / 3600.0
        decayed = baseline + (value - baseline) * (0.5 ** (hours / half_life))
        if abs(decayed - value) > 0.0005:
            store.write("mood.json", {"value": round(decayed, 4), "baseline": baseline, "ts": int(now)})
            changed = True

    try:
        state_now = store.read("rhythm/state.json", {}) or {}
        current_id = str((state_now.get("activity") or {}).get("id") or "")
        if mods.get("body", True):
            body.advance(store, now, templates, activity_id=current_id, slot=block)
        if mods.get("relation", True):
            relation.check_broken(store, now, templates)
    except Exception:  # noqa: BLE001 - these layers must never stop the world
        pass

    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    life = store.read("her_life.json", {}) or {}
    if life.get("date") != today:
        store.write("her_life.json", {"date": today, "events": [], "discovery": ""})
        changed = True
    return changed
