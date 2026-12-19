# -*- coding: utf-8 -*-
"""Persona templates: what makes this character *this* character.

The engine never hard-codes who the character is. Gender, age, name, temper and
habits all come from six JSON files:

    example.json    who it is (name / pronoun / gender / speaking style)
    emotion.json    which feelings exist, how long they last, what triggers them
    relation.json   what counts as a promise, a broken promise, a sulk
    body.json       energy curve, optional cycle module, getting sick
    proactive.json  when it may speak first, how often, quiet hours
    hobbies.json    how many long-running projects, how they advance

The administrator page writes validated user copies into
``plugin_data/astrbot_plugin_companion/persona``; the code only reads them. Missing or broken files fall back to the
packaged defaults so the plugin never dies on a bad config.
"""

from __future__ import annotations

import json
from pathlib import Path

FILES = ("example", "emotion", "relation", "body", "proactive", "hobbies")

# Minimal built-in defaults: used when a file is missing or unreadable.
DEFAULTS: dict[str, dict] = {
    "example": {
        "name": "TA",
        "nickname": "",
        "age": 0,
        "gender": "",
        "pronoun": "TA",
        "owner_call": "你",
        "timezone": "Asia/Shanghai",
        "city": "",
        "district": "",
        "one_line": "",
        "speaking_style": [],
        "dislikes": [],
    },
    "emotion": {
        "half_life_min": 12,
        "decay_to_baseline": True,
        "emotions": [],
        "triggers": [],
        "soothe": {"match": [], "effects": {}},
        "cooldown": {"same_trigger_min": 30, "factor": 0.6},
    },
    "relation": {
        "promise": {"match": [], "default_hours": 24, "max_open": 8},
        "broken": {"mood_delta": -0.08, "emotion": {}, "same_target_hours": 72},
        "sulk": {"max_rounds": 2, "reply_style": "", "escalate_if_repeated": 1.5},
        "makeup": {"match": [], "cooldown_min": 10},
        "disagree": {"enabled": False, "probability": 0.0, "topics": []},
    },
    "body": {
        "energy": {
            "start": 0.75,
            "decay_per_hour": 0.06,
            "sleep_recover_per_hour": 0.12,
            "nap_recover": 0.2,
            "meal_recover": 0.15,
            "low_threshold": 0.25,
        },
        "cycle": {"enabled": False, "length_days": 28, "active_days": 0, "intensity_curve": []},
        "sleep": {"need_hours": 8, "debt_threshold_hours": 2},
        "sick": {"trigger": [], "probability": 0.0, "duration_hours": [12, 36]},
        "refuse": {"enabled": True, "pain_threshold": 0.6, "energy_threshold": 0.2},
    },
    "proactive": {
        "enabled": False,
        "daily_cap": 1,
        "min_score": 0.55,
        "same_topic_hours": 24,
        "quiet_hours": ["23:30", "08:00"],
    },
    "hobbies": {"slots": 2, "resume_after_break": True, "projects": [], "max_open": 2},
}


def _read_one(path: Path) -> tuple[dict, str]:
    """Read one template file.

    Args:
        path: JSON file path.

    Returns:
        Tuple of (parsed dict, warning message). Warning is "" on success; on
        failure the dict is empty and the caller merges the default.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, ""
    except Exception as exc:  # noqa: BLE001 - a bad file must not kill startup
        return {}, f"{path.name}: {exc}"
    if not isinstance(data, dict):
        return {}, f"{path.name}: not an object"
    return data, ""


def _merge(default: dict, override: dict) -> dict:
    """Deep-merge override onto default (override wins, dicts merge).

    Args:
        default: Built-in defaults.
        override: Values from the template file.

    Returns:
        New merged dict.
    """
    out = dict(default)
    for key, value in (override or {}).items():
        if key.startswith("_"):
            continue  # _note / _comment fields are documentation only
        base = out.get(key)
        if isinstance(base, dict) and isinstance(value, dict):
            out[key] = _merge(base, value)
        else:
            out[key] = value
    return out


def load(persona_dir: Path | str | None) -> dict:
    """Load all persona templates.

    Args:
        persona_dir: Directory holding the six JSON files. May be None.

    Returns:
        Dict keyed by template name, plus ``_warnings`` (list of strings) and
        ``_dir`` (the directory used). Never raises.
    """
    result: dict = {"_warnings": [], "_dir": str(persona_dir or "")}
    base = Path(persona_dir) if persona_dir else None
    for name in FILES:
        data: dict = {}
        if base is not None:
            data, warn = _read_one(base / f"{name}.json")
            if warn:
                result["_warnings"].append(warn)
        result[name] = _merge(DEFAULTS[name], data)
    return result


def resolve_name(config: dict | None, templates: dict) -> str:
    """Pick the display name.

    Precedence: ``persona_name`` (new key) > ``her_name`` (legacy key) >
    ``templates.example.name`` > ``"TA"``.

    Args:
        config: Plugin config dict.
        templates: Result of :func:`load`.

    Returns:
        Name, trimmed to 40 characters.
    """
    cfg = config or {}
    for key in ("persona_name", "her_name"):
        value = str(cfg.get(key) or "").strip()
        if value:
            return value[:40]
    example = templates.get("example") or {}
    return str(example.get("name") or "TA").strip()[:40] or "TA"


def pronoun(templates: dict) -> str:
    """Return the third-person pronoun for this character.

    Args:
        templates: Result of :func:`load`.

    Returns:
        Pronoun string, ``"TA"`` when unset.
    """
    example = templates.get("example") or {}
    return str(example.get("pronoun") or "TA").strip() or "TA"


def gender(templates: dict) -> str:
    """Return the declared gender.

    Args:
        templates: Result of :func:`load`.

    Returns:
        Free-form string; empty means "not specified".
    """
    example = templates.get("example") or {}
    return str(example.get("gender") or "").strip()


def cycle_enabled(templates: dict) -> bool:
    """Report whether the optional cycle module is switched on.

    Args:
        templates: Result of :func:`load`.

    Returns:
        True only when ``body.cycle.enabled`` is truthy.
    """
    body = templates.get("body") or {}
    cycle = body.get("cycle") or {}
    return bool(cycle.get("enabled"))
