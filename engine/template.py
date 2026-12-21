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
import math
from pathlib import Path

FILES = ("example", "emotion", "relation", "body", "proactive", "hobbies")

# Minimal built-in defaults: used when a file is missing or unreadable.
DEFAULTS: dict[str, dict] = {
    "example": {
        "name": "TA",
        "pronoun": "TA",
    },
    "emotion": {
        "half_life_min": 12,
        "decay_to_baseline": True,
        "mood": {
            "baseline": 0.62,
            "half_life_hours": 2.0,
            "positive_delta": 0.02,
            "negative_delta": -0.01,
            "neutral_delta": 0.004,
            "positive_words": [
                "喜欢", "想你", "爱你", "抱", "亲", "乖",
                "可爱", "辛苦", "谢谢", "夸", "好棒", "开心",
            ],
            "negative_words": [
                "累", "烦", "难过", "生气", "委屈", "对不起", "讨厌", "滚",
            ],
        },
        "mood_hint": {
            "tiers": [
                {"threshold": 0.7, "word": "心情不错"},
                {"threshold": 0.5, "word": "心情平常"},
                {"threshold": 0.3, "word": "有点低落"},
                {"threshold": 0.0, "word": "心情很差"},
            ],
        },
        "emotions": [],
        "triggers": [],
        "soothe": {"match": [], "effects": {}},
        "cooldown": {"same_trigger_min": 30, "factor": 0.6},
    },
    "relation": {
        "promise": {
            "match": [
                "明天带你去", "周末一起", "下次陪你", "答应你", "改天带",
                "今晚陪你", "后天带你去", "明天陪你", "明天我陪你", "明天给你", "明天一起去",
            ],
            "default_hours": 24, "max_open": 8, "done_match": [], "cancel_match": [],
        },
        "broken": {"mood_delta": -0.08, "emotion": {}},
        "sulk": {"max_rounds": 2},
        "makeup": {"match": []},
    },
    "body": {
        "energy_hint": {
            "tiers": [
                {"threshold": 0.7, "word": "精神不错"},
                {"threshold": 0.45, "word": "还行"},
                {"threshold": 0.25, "word": "有点累"},
                {"threshold": 0.0, "word": "很累"},
            ],
        },
        "energy": {
            "start": 0.75,
            "decay_per_hour": 0.06,
            "sleep_recover_per_hour": 0.12,
            "nap_recover": 0.2,
            "meal_recover": 0.15,
        },
        "cycle": {"enabled": False, "length_days": 28, "active_days": 0, "intensity_curve": [], "energy_penalty": 0.0},
        "sick": {"trigger": [], "probability": 0.0, "duration_hours": [12, 36], "pain_extra": 0.2, "energy_cap": 0.35},
        "world": {"home_name": "家", "district": "", "places": []},
        "schedule": {
            "enabled": True,
            "items": [
                {"start": "07:00", "id": "eat", "label": "早饭", "location": "餐厅", "map_place": "", "away": False, "energy_per_hour": -0.06, "energy_on_enter": 0.15},
                {"start": "07:40", "id": "study", "label": "看书", "location": "书房", "map_place": "", "away": False, "energy_per_hour": -0.06, "energy_on_enter": 0},
                {"start": "12:00", "id": "eat", "label": "午饭", "location": "餐厅", "map_place": "", "away": False, "energy_per_hour": -0.06, "energy_on_enter": 0.15},
                {"start": "12:40", "id": "nap", "label": "午睡", "location": "卧室", "map_place": "", "away": False, "energy_per_hour": 0.12, "energy_on_enter": 0.2},
                {"start": "13:40", "id": "draw", "label": "画画", "location": "客厅", "map_place": "", "away": False, "energy_per_hour": -0.06, "energy_on_enter": 0},
                {"start": "18:00", "id": "eat", "label": "晚饭", "location": "餐厅", "map_place": "", "away": False, "energy_per_hour": -0.06, "energy_on_enter": 0.15},
                {"start": "18:40", "id": "out", "label": "出门", "location": "外面", "map_place": "", "away": True, "energy_per_hour": -0.06, "energy_on_enter": 0},
                {"start": "19:40", "id": "watch", "label": "看番", "location": "客厅", "map_place": "", "away": False, "energy_per_hour": -0.06, "energy_on_enter": 0},
                {"start": "23:00", "id": "sleep", "label": "睡觉", "location": "卧室", "map_place": "", "away": False, "energy_per_hour": 0.12, "energy_on_enter": 0},
            ]
        },
    },
    "proactive": {
        "enabled": False,
        "daily_cap": 1,
        "min_score": 0.55,
        "same_topic_hours": 24,
        "quiet_hours": ["23:30", "08:00"],
    },
    "hobbies": {"projects": []},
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


def _finite_number(value, default=None):
    """Return *value* as a finite float, or *default* when it is unusable."""
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def mood_config(templates: dict | None) -> dict:
    """Return the effective mood decay / chat parameters.

    Values come from ``templates.emotion.mood``; missing or unusable fields
    fall back to the built-in defaults so old states keep their old behaviour.

    Args:
        templates: Loaded persona templates, or None.

    Returns:
        Dict with baseline, half_life_hours, positive_delta, negative_delta,
        neutral_delta, positive_words and negative_words.
    """
    default = DEFAULTS["emotion"]["mood"]
    raw = {}
    if isinstance(templates, dict):
        emotion = templates.get("emotion")
        if isinstance(emotion, dict) and isinstance(emotion.get("mood"), dict):
            raw = emotion["mood"]

    baseline = _finite_number(raw.get("baseline"), default["baseline"])
    baseline = max(0.0, min(1.0, baseline))
    half_life = _finite_number(raw.get("half_life_hours"), default["half_life_hours"])
    if half_life <= 0:
        half_life = float(default["half_life_hours"])

    out = {
        "baseline": baseline,
        "half_life_hours": half_life,
    }
    for key in ("positive_delta", "negative_delta", "neutral_delta"):
        out[key] = _finite_number(raw.get(key), default[key])
    for key in ("positive_words", "negative_words"):
        words = raw.get(key)
        if isinstance(words, (list, tuple)):
            out[key] = [str(word).strip() for word in words
                        if isinstance(word, str) and word.strip()]
        else:
            out[key] = list(default[key])
    return out


def hint_tiers(templates: dict | None, section: str, key: str) -> list[tuple[float, str]]:
    """Return configured ``(threshold, word)`` state-hint buckets, high to low.

    Args:
        templates: Loaded persona templates, or None.
        section: Template file name (``body`` or ``emotion``).
        key: Hint block name (``energy_hint`` or ``mood_hint``).

    Returns:
        List of ``(threshold, word)`` pairs sorted by threshold descending.
        Missing or unusable tiers fall back to the built-in defaults.
    """
    fallback = [(float(row["threshold"]), str(row["word"]))
                for row in DEFAULTS[section][key]["tiers"]]
    raw = None
    if isinstance(templates, dict):
        group = templates.get(section)
        if isinstance(group, dict):
            spec = group.get(key)
            if isinstance(spec, dict):
                raw = spec.get("tiers")
            elif isinstance(spec, (list, tuple)):
                raw = spec
    if not isinstance(raw, (list, tuple)) or not raw:
        return fallback
    rows = []
    for item in raw:
        if isinstance(item, dict):
            threshold = _finite_number(item.get("threshold"))
            word = str(item.get("word") or "").strip()
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            threshold = _finite_number(item[0])
            word = str(item[1] or "").strip()
        else:
            continue
        if threshold is not None and word:
            rows.append((threshold, word))
    if not rows:
        return fallback
    rows.sort(key=lambda row: row[0], reverse=True)
    return rows
