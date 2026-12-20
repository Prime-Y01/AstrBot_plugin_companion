# -*- coding: utf-8 -*-
"""Template-driven hobbies: long-running projects that survive interruptions.

The template says how many projects may run at once, what each one is called,
which activity advances it, and how many minutes per step. The engine only
keeps the ledger: minutes accumulate, steps advance, nothing resets when the
activity is interrupted.
"""

from __future__ import annotations

import time
from datetime import datetime
from math import isfinite

from . import growth
from .store import Store
from .template import DEFAULTS

# Which rhythm activity advances which project kind.
ACTIVITY_KIND = {
    "watch": "watch",
    "draw": "draw",
    "game": "game",
    "study": "read",
    "read": "read",
}


def _spec(templates) -> dict:
    """Pick the hobbies spec out of loaded templates.

    Args:
        templates: Result of :func:`engine.template.load`, or None.

    Returns:
        Hobbies spec dict (never None).
    """
    if isinstance(templates, dict):
        spec = templates.get("hobbies")
        if isinstance(spec, dict):
            return spec
    return DEFAULTS["hobbies"]


def _state(store: Store) -> dict:
    """Read the hobby ledger.

    Args:
        store: State store.

    Returns:
        Dict with a ``projects`` mapping.
    """
    data = store.read("hobbies.json", {}) or {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("projects"), dict):
        data["projects"] = {}
    return data


def advance(store: Store, activity_id, minutes, now=None, templates=None, *, growth_enabled=True) -> list[str]:
    """Accumulate minutes on every project this activity feeds.

    Args:
        store: State store.
        activity_id: Current rhythm activity id.
        minutes: Minutes spent on it since the last call.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        Ids of projects that advanced at least one step.
    """
    spec = _spec(templates)
    activity_id = str(activity_id or "")
    # ``activity_id`` on a project is the generic, user-defined link to any
    # timetable activity. The old kind lookup only serves legacy presets.
    legacy_kind = ACTIVITY_KIND.get(activity_id)
    data = _state(store)
    # Pending events survive a failure between JSON replacement and SQLite commit.
    if growth_enabled and data.get("pending_growth"):
        _flush(store, data)
    try:
        minutes = float(minutes or 0)
    except (TypeError, ValueError):
        return []
    if not activity_id or not isfinite(minutes) or minutes <= 0:
        return []
    now = time.time() if now is None else float(now)
    # The cursor and progress are committed in the same file. A replay overlaps
    # an already-accounted interval even if the rhythm file still has its old cursor.
    if "accounted_until" in data:
        minutes = min(minutes, (now - data["accounted_until"]) / 60)
    if minutes <= 0:
        return []
    data["accounted_until"] = now
    advanced: list[str] = []
    for project in spec.get("projects") or []:
        if not isinstance(project, dict):
            continue
        if project.get("activity_id") is not None:
            if str(project.get("activity_id")) != activity_id:
                continue
        elif legacy_kind is None or str(project.get("kind") or "") != legacy_kind:
            continue
        pid = str(project.get("id") or project.get("name") or "")
        if not pid:
            continue
        entry = data["projects"].get(pid)
        if not isinstance(entry, dict):
            entry = {"step": 0, "minutes": 0.0, "days": []}
        total = len(project.get("steps") or [])
        if entry.get("step", 0) >= total:
            data["projects"][pid] = entry
            continue
        try:
            step_minutes = float(project.get("minutes_per_step") or 30)
        except (TypeError, ValueError):
            continue
        if not isfinite(step_minutes) or step_minutes <= 0:
            continue
        entry["minutes"] = round(float(entry.get("minutes") or 0) + minutes, 8)
        if entry["minutes"] >= step_minutes:
            steps = int(entry["minutes"] // step_minutes)
            steps = min(steps, total - int(entry.get("step") or 0))
            entry["minutes"] = round(entry["minutes"] - steps * step_minutes, 8)
            entry["step"] = int(entry.get("step") or 0) + steps
            if entry["step"] == total:
                entry["completed_at"] = round(now - entry["minutes"] * 60)
                entry["minutes"] = 0.0
                if growth_enabled:
                    data.setdefault("pending_growth", []).append({
                        "identity": pid, "text": "完成了「%s」" % (project.get("name") or pid),
                        "persona": growth.persona_name(store, templates), "ts": entry["completed_at"],
                        "kind": "project", "source": "hobby",
                    })
            advanced.append(pid)
        day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        days = entry.get("days") if isinstance(entry.get("days"), list) else []
        if day not in days:
            days = (days + [day])[-30:]
        entry["days"] = days
        entry["last_at"] = int(now)
        data["projects"][pid] = entry
    store.write("hobbies.json", data)
    if growth_enabled and data.get("pending_growth"):
        _flush(store, data)
    return advanced


def _flush(store, data):
    for event in data["pending_growth"]:
        growth.record(store, **event)
    del data["pending_growth"]
    store.write("hobbies.json", data)


def account_activity(store, state, now, templates, modules):
    if not modules.get("hobbies", True):
        return
    activity = state.get("activity") or {}
    start = max(float(state.get("_tick_at") or state.get("updated_at") or now),
                float(activity.get("started") or 0))
    end = min(now, float(activity.get("expected_end") or now))
    advance(store, activity.get("id"), (end - start) / 60, end, templates,
            growth_enabled=modules.get("growth", True))


def view(store: Store, now=None, templates=None) -> list[dict]:
    """Describe every configured project for the panel / prompt.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        List of dicts with ``id`` / ``name`` / ``step`` / ``total`` / ``done``.
    """
    spec = _spec(templates)
    data = _state(store)
    rows = []
    for project in spec.get("projects") or []:
        if not isinstance(project, dict):
            continue
        pid = str(project.get("id") or project.get("name") or "")
        steps = project.get("steps") or []
        entry = data["projects"].get(pid) or {}
        step = int(entry.get("step") or 0)
        rows.append({
            "id": pid,
            "name": str(project.get("name") or pid),
            "step": min(step, len(steps)),
            "total": len(steps),
            "done": bool(steps) and step >= len(steps),
            "minutes": round(float(entry.get("minutes") or 0), 1),
        })
    return rows


def continuity(store: Store, now=None, templates=None) -> list[str]:
    """Projects that were touched on each of the last N days.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        Names of projects that meet the configured streak.
    """
    spec = _spec(templates)
    streak = max(1, int((spec.get("continuity") or {}).get("days") or 3))
    now = time.time() if now is None else float(now)
    data = _state(store)
    out = []
    for project in spec.get("projects") or []:
        if not isinstance(project, dict):
            continue
        pid = str(project.get("id") or project.get("name") or "")
        entry = data["projects"].get(pid) or {}
        days = [str(d) for d in (entry.get("days") or [])]
        needed = [
            datetime.fromtimestamp(now - i * 86400).strftime("%Y-%m-%d")
            for i in range(streak)
        ]
        if all(day in days for day in needed):
            out.append(str(project.get("name") or pid))
    return out
