# -*- coding: utf-8 -*-
"""Chat -> state bridge. No LLM calls; only local JSON/SQLite updates."""
from __future__ import annotations

import time
from datetime import datetime

from . import body, emotion, hobbies, relation
from .growth import maybe_add_first
from .memory import append_memory
from .store import Store
from .template import mood_config


def _clamp(value):
    return max(0.0, min(1.0, value))


def _bump_mood(store, now, delta, settings=None):
    settings = settings or mood_config(None)
    baseline = settings["baseline"]
    mood = store.read("mood.json", {}) or {}
    try:
        value = float(mood.get("value"))
    except (TypeError, ValueError):
        value = baseline
    value = _clamp(value + delta)
    store.write("mood.json", {"value": round(value, 4), "baseline": baseline, "ts": int(now)})
    return value


def _set_chat_activity(store, now, templates, modules):
    state = store.read("rhythm/state.json", {}) or {}
    hobbies.account_activity(store, state, now, templates, modules)
    old = state.get("activity") if isinstance(state.get("activity"), dict) else {}
    history = state.get("history") if isinstance(state.get("history"), list) else []
    history = history[-48:] + [{"id": old.get("id") or "idle", "to": int(now)}]
    state["activity"] = {
        "id": "chat_together",
        "label": "陪你聊天",
        "started": int(now),
        "expected_end": int(now + 10 * 60),
        "with_owner": True,
        "deep": False,
    }
    state["with_owner"] = True
    state["history"] = history
    state["updated_at"] = int(now)
    store.write("rhythm/state.json", state)

    now_data = store.read("now.json", {}) or {}
    place = now_data.get("place") if isinstance(now_data.get("place"), dict) else {}
    if place.get("kind") != "out":
        now_data["place"] = {"id": "home", "name": "家", "kind": "home", "district": ""}
        now_data["room"] = {"id": "living", "name": "客厅", "together": True}
    now_data["updated_at"] = int(now)
    store.write("now.json", now_data)


def _touch_life(store, now):
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    life = store.read("her_life.json", {}) or {}
    if life.get("date") != today:
        life = {"date": today, "events": [], "discovery": ""}
    events = [str(item) for item in (life.get("events") or []) if str(item).strip()]
    if "和你说了一会儿话" not in events:
        events.append("和你说了一会儿话")
    life["events"] = events[-3:]
    life["date"] = today
    store.write("her_life.json", life)


def _touch_emotion(store, now, text, templates=None):
    """Let the message move feelings, per the persona template.

    Args:
        store: State store.
        now: Current timestamp.
        text: Owner message.
        templates: Loaded persona templates.

    Returns:
        List of applied trigger ids.
    """
    return emotion.observe(store, text, now=now, templates=templates)


def on_message(store: Store, text_value, is_owner=True, now=None,
               remember=True, growth=True, memory_interval=120, templates=None,
               modules=None, memory_core=None):
    """Update mood/activity/emotion/today/memory from one real owner message."""
    text_value = (text_value or "").strip()
    if not text_value:
        return {}
    if not is_owner:
        return {}
    now = time.time() if now is None else float(now)
    settings = mood_config(templates)
    positive = any(word in text_value for word in settings["positive_words"])
    negative = any(word in text_value for word in settings["negative_words"])
    if positive:
        delta = settings["positive_delta"]
    elif negative:
        delta = settings["negative_delta"]
    else:
        delta = settings["neutral_delta"]

    mood = _bump_mood(store, now, delta, settings)
    mods = modules if isinstance(modules, dict) else {}
    _set_chat_activity(store, now, templates, mods)
    _touch_life(store, now)
    emotions = []
    sickness = ""
    rel = {"promise": "", "promise_id": "", "id": "", "due": 0, "made_up": False,
           "done": [], "cancelled": []}
    sulk = ""
    broken = []
    if mods.get("emotion", True):
        emotions = _touch_emotion(store, now, text_value, templates)
    if mods.get("body", True):
        sickness = body.on_message(store, text_value, now=now, templates=templates)
    if mods.get("relation", True):
        # Enforce deadlines before reading this message: an overdue promise is
        # already broken even if this owner message says it was fulfilled later.
        broken = relation.check_broken(store, now=now, templates=templates)
        rel = relation.observe(store, text_value, now=now, templates=templates)
        sulk = relation.note_owner_message(store, now=now, templates=templates)
        if broken:
            try:
                mood = float((store.read("mood.json", {}) or {}).get("value", mood))
            except (TypeError, ValueError):
                pass
    store.append_jsonl("timeline/%s.jsonl" % datetime.fromtimestamp(now).strftime("%Y-%m-%d"), {
        "ts": int(now),
        "kind": "chat",
        "text": "对话",
    })

    memory_item = None
    chat_state = store.read("chat_state.json", {}) or {}
    try:
        last_memory = float(chat_state.get("last_memory_at") or 0)
    except (TypeError, ValueError):
        last_memory = 0
    if remember and len(text_value) >= 4 and now - last_memory >= max(10, int(memory_interval)):
        memory_item = append_memory(store, "你说：" + text_value[:140], kind="事件", tags=["对话"], now=now)
        if memory_core is not None:
            # 同一个事实也写进内置记忆库（面板星图和数据都在自己库里）
            memory_core.remember("你说：" + text_value[:140], kind="对话", now=now)
        store.write("chat_state.json", {"last_memory_at": int(now)})

    growth_key = maybe_add_first(store, text_value, now, templates) if growth and mods.get("growth", True) else None
    return {
        "mood": mood,
        "positive": positive,
        "emotions": emotions,
        "sickness": sickness,
        "relation": rel,
        "sulk": sulk,
        "broken": broken,
        "negative": negative,
        "memory": memory_item is not None,
        "growth": growth_key,
    }
