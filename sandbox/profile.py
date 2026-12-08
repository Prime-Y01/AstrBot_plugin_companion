#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""沙箱配置面：profile（初始状态）、预设、state 白名单、observe 白名单。

三类配置：

1. ``profile``：起点 + 种子 + 初始状态。状态字段写死在 :data:`STATE_FIELDS`，
   不认识的字段直接报 :class:`ConfigError`（CLI 退出码 2），不静默忽略。
2. ``timeline``：由 ``script.py`` 解析；其中 ``set`` 复用本模块的
   :func:`validate_state` / :func:`apply_state`。
3. ``observe``：报告里看哪些量；名字写死在 :data:`OBSERVE_FIELDS`。

本模块只读写沙箱自己的 ``engine.store.Store``，不 import 生产模块、不调 LLM、
不联网、不碰宿主 ``data/``。
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))
HERE = Path(__file__).resolve().parent
PRESET_DIR = HERE / "presets"
MOOD_FILE = "mood.json"

PROFILE_KEYS = ("start", "seed", "state")
PRESET_KEYS = ("name", "description", "profile", "timeline", "observe")

# profile.state / timeline[].set 只支持这些字段（README 有同一张表）。
STATE_FIELDS = (
    "activity",
    "cycle_day",
    "desire",
    "energy",
    "health",
    "location",
    "mood",
    "place",
    "wallet",
    "weather",
    "with_owner",
)

# observe 支持的报告字段；不传时用 DEFAULT_OBSERVE。
OBSERVE_FIELDS = (
    "activity",
    "cycle_day",
    "desire",
    "emotion",
    "energy",
    "health",
    "location",
    "memory_count",
    "mood",
    "place",
    "wallet",
    "weather",
    "timeline_count",
    "transitions",
    "with_owner",
)
DEFAULT_OBSERVE = ("activity", "emotion", "mood", "memory_count")

# state.activity 的内置显示名与持续时长；未知 id 原样显示，默认 30 分钟。
ACTIVITY_LABELS = {
    "sleep": "睡觉",
    "eat": "吃饭",
    "study": "看书",
    "nap": "午睡",
    "draw": "画画",
    "out": "出门",
    "watch": "看番",
    "lie": "躺着",
    "idle": "发呆",
    "work": "工作",
}
ACTIVITY_MINUTES = {
    "sleep": 180,
    "eat": 40,
    "study": 45,
    "nap": 40,
    "draw": 50,
    "out": 30,
    "watch": 60,
    "lie": 30,
    "idle": 30,
    "work": 60,
}

# state.location 的内置地点；未知 id 也接受，用通用结构落盘。
LOCATIONS = {
    "home": (
        {"id": "home", "name": "家", "kind": "home", "district": ""},
        {"id": "living", "name": "客厅", "together": False},
    ),
    "outside": (
        {"id": "outside", "name": "附近", "kind": "out", "district": ""},
        {"id": "outside", "name": "外面", "together": False},
    ),
    "work": (
        {"id": "work", "name": "公司", "kind": "work", "district": ""},
        {"id": "office", "name": "工位", "together": False},
    ),
}

# seed 显式给出时，示例世界的情绪基线加这么多以内的确定性微扰。
EMOTION_JITTER = 0.03


class ConfigError(ValueError):
    """配置写错（profile / timeline / observe）；CLI 统一映射成退出码 2。"""


def _clamp(value):
    return max(0.0, min(1.0, float(value)))


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_start(value, default=None):
    """把 profile.start 解析成 epoch 秒；``None``/空串返回 ``default``。

    Raises:
        ConfigError: 不是 ISO 8601 文本。
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str):
        raise ConfigError("profile.start 必须是 ISO 8601 字符串，例如 2026-11-09T23:30")
    text = value.strip()
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ConfigError("profile.start 不是合法 ISO 8601：%s" % text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=TZ)
    return stamp.timestamp()


def parse_seed(value):
    """校验 seed；``None`` 返回 ``None``。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError("seed 必须是整数（收到 %r）" % (value,))
    return int(value)


def _validate_number(name, value, low=0.0, high=1.0):
    if not _is_number(value):
        raise ConfigError("state.%s 必须是数字（收到 %r）" % (name, value))
    number = float(value)
    if number < low or number > high:
        raise ConfigError("state.%s 必须在 %s..%s 之间（收到 %r）" % (name, low, high, value))
    return round(number, 3)


def _validate_text(name, value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("state.%s 必须是非空字符串（收到 %r）" % (name, value))
    return value.strip()


def validate_state(state, where="state"):
    """校验并规范化一份状态覆盖，保持 :data:`STATE_FIELDS` 的顺序。

    Args:
        state: 用户给的 ``state`` / ``set`` 对象。
        where: 报错时用的位置前缀，例如 ``profile.state`` / ``timeline 第 1 条 set``。

    Returns:
        只含白名单字段、值为规范化后类型的新 dict。

    Raises:
        ConfigError: 不是对象、字段不认识、值类型/范围不对。
    """
    if state is None:
        return {}
    if not isinstance(state, dict):
        raise ConfigError("%s 必须是对象（收到 %s）" % (where, type(state).__name__))
    unknown = [key for key in state if key not in STATE_FIELDS]
    if unknown:
        raise ConfigError(
            "%s 不支持字段 %s；支持：%s"
            % (where, "、".join(repr(str(key)) for key in unknown), "、".join(STATE_FIELDS))
        )
    clean = {}
    for name in STATE_FIELDS:
        if name not in state:
            continue
        value = state[name]
        if name in ("activity", "location", "place", "weather", "health"):
            clean[name] = _validate_text(name, value)
        elif name == "wallet":
            clean[name] = _validate_number(name, value, 0.0, 1_000_000_000.0)
        elif name == "with_owner":
            if not isinstance(value, bool):
                raise ConfigError("state.with_owner 必须是 true/false（收到 %r）" % (value,))
            clean[name] = value
        elif name == "cycle_day":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError("state.cycle_day 必须是整数（收到 %r）" % (value,))
            if value < 1 or value > 90:
                raise ConfigError("state.cycle_day 必须在 1..90 之间（收到 %r）" % (value,))
            clean[name] = int(value)
        else:  # energy / desire / mood
            clean[name] = _validate_number(name, value)
    return clean


def validate_profile(payload, source="profile"):
    """校验一份 profile 对象，返回规范化结果。

    Returns:
        ``{"start": str|None, "start_ts": float|None, "seed": int|None,
        "state": dict, "path": None, "source": str}``。
    """
    if not isinstance(payload, dict):
        raise ConfigError("%s 顶层必须是对象" % source)
    unknown = [key for key in payload if key not in PROFILE_KEYS]
    if unknown:
        raise ConfigError(
            "%s 不支持的键 %s；只支持：%s"
            % (source, "、".join(repr(str(key)) for key in unknown), "、".join(PROFILE_KEYS))
        )
    start = payload.get("start")
    if start is not None and not isinstance(start, str):
        raise ConfigError("%s.start 必须是 ISO 8601 字符串" % source)
    start_text = start.strip() if isinstance(start, str) else None
    start_ts = parse_start(start_text)
    return {
        "start": start_text or None,
        "start_ts": start_ts,
        "seed": parse_seed(payload.get("seed")),
        "state": validate_state(payload.get("state", {}), "%s.state" % source),
        "path": None,
        "source": source,
    }


def _read_json(path, label):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ConfigError("%s不存在：%s" % (label, path))
    except OSError as exc:
        raise ConfigError("读不了%s（%s）：%s" % (label, path, exc))
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError("%s不是合法 JSON（%s）：%s" % (label, path.name, exc))


def load_profile(path):
    """读取并校验一个 profile JSON 文件。"""
    profile_path = Path(path).expanduser()
    payload = _read_json(profile_path, "profile ")
    result = validate_profile(payload, "profile %s" % profile_path.name)
    result["path"] = profile_path
    result["source"] = "file"
    return result


def resolve_preset(value):
    """把 ``--preset`` 的值（名字或路径）解析成 JSON 路径。"""
    raw = str(value or "").strip()
    if not raw:
        raise ConfigError("--preset 需要预设名，例如 quarrel")
    names = sorted(path.stem for path in PRESET_DIR.glob("*.json"))
    candidate = Path(raw).expanduser()
    try:
        if candidate.is_file():
            return candidate.resolve()
    except OSError:
        pass
    if not candidate.suffix:
        builtin = PRESET_DIR / (raw + ".json")
        if builtin.is_file():
            return builtin.resolve()
    raise ConfigError(
        "预设不存在：%s（可用：%s）" % (raw, "、".join(names) if names else "无")
    )


def load_preset(value):
    """读取一个预设：``profile`` + ``timeline`` + ``observe`` 三段。

    ``timeline`` 只检查顶层是数组；逐条校验在 ``script.parse`` 里做（需要
    profile.start 才能解析相对时间）。
    """
    path = resolve_preset(value)
    payload = _read_json(path, "预设 ")
    if not isinstance(payload, dict):
        raise ConfigError("预设 %s 顶层必须是对象" % path.name)
    unknown = [key for key in payload if key not in PRESET_KEYS]
    if unknown:
        raise ConfigError(
            "预设 %s 不支持的键 %s；只支持：%s"
            % (path.name, "、".join(repr(str(key)) for key in unknown), "、".join(PRESET_KEYS))
        )
    profile = validate_profile(
        payload.get("profile", {}), "预设 %s 的 profile" % path.stem
    )
    profile["path"] = path
    profile["source"] = "preset"
    timeline = payload.get("timeline", [])
    if not isinstance(timeline, list):
        raise ConfigError("预设 %s 的 timeline 必须是数组" % path.name)
    observe = normalise_observe(payload.get("observe"), where="预设 %s 的 observe" % path.name)
    return {
        "name": str(payload.get("name") or path.stem),
        "description": str(payload.get("description") or ""),
        "path": path,
        "profile": profile,
        "timeline": timeline,
        "observe": observe,
    }


def normalise_observe(value, where="observe"):
    """校验 ``observe``，支持 ``"a,b"`` 字符串或字符串数组；None 用默认集合。"""
    if value is None:
        return list(DEFAULT_OBSERVE)
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple)):
        items = []
        for item in value:
            if not isinstance(item, str):
                raise ConfigError("%s 里的每一项都必须是字符串（收到 %r）" % (where, item))
            if item.strip():
                items.append(item.strip())
    else:
        raise ConfigError("%s 必须是数组或逗号分隔字符串" % where)
    if not items:
        raise ConfigError("%s 不能为空；支持：%s" % (where, "、".join(OBSERVE_FIELDS)))
    result = []
    for item in items:
        name = item.lower()
        if name not in OBSERVE_FIELDS:
            raise ConfigError(
                "%s 不支持 %r；支持：%s" % (where, item, "、".join(OBSERVE_FIELDS))
            )
        if name not in result:
            result.append(name)
    return result


def _phase(day, body):
    """按周期天数给一个粗略 phase（沙箱不消费，只让状态自洽）。"""
    try:
        period = int(body.get("period") or 5)
    except (TypeError, ValueError):
        period = 5
    if day <= period:
        return "menstrual"
    if day < 13:
        return "follicular"
    if day < 17:
        return "ovulation"
    return "luteal"


def _location(value):
    """state.location -> (place, room)；未知 id 也接受。"""
    if value in LOCATIONS:
        place, room = LOCATIONS[value]
        return dict(place), dict(room)
    return (
        {"id": value, "name": value, "kind": "other", "district": ""},
        {"id": value, "name": value, "together": False},
    )


def read_state(store):
    """读回白名单里的当前状态，供 observe / set 的前后对比用。"""
    rhythm = store.read("rhythm/state.json", {}) or {}
    body = store.read("rhythm/body.json", {}) or {}
    mood = store.read(MOOD_FILE, {}) or {}
    now_data = store.read("now.json", {}) or {}
    if not isinstance(rhythm, dict):
        rhythm = {}
    if not isinstance(body, dict):
        body = {}
    if not isinstance(mood, dict):
        mood = {}
    if not isinstance(now_data, dict):
        now_data = {}
    activity = rhythm.get("activity") if isinstance(rhythm.get("activity"), dict) else {}
    place = now_data.get("place") if isinstance(now_data.get("place"), dict) else {}
    value = mood.get("value")
    try:
        mood_value = round(_clamp(float(value)), 3)
    except (TypeError, ValueError):
        mood_value = None
    with_owner = rhythm.get("with_owner")
    if not isinstance(with_owner, bool):
        with_owner = bool(activity.get("with_owner"))
    reality = store.read("reality.json", {}) or {}
    wallet = store.read("wallet.json", {}) or {}
    health = store.read("health.json", {}) or {}
    weather = reality.get("weather") if isinstance(reality, dict) else {}
    weather_text = weather.get("text") if isinstance(weather, dict) else None
    try:
        balance = round(float(wallet.get("balance")), 3) if isinstance(wallet, dict) else None
    except (TypeError, ValueError):
        balance = None
    health_status = health.get("status") if isinstance(health, dict) else None
    return {
        "activity": activity.get("id"),
        "energy": body.get("energy"),
        "cycle_day": body.get("day"),
        "desire": body.get("libido"),
        "health": health_status,
        "mood": mood_value,
        "with_owner": with_owner,
        "location": place.get("id"),
        "place": place.get("name") or place.get("id"),
        "wallet": balance,
        "weather": weather_text,
    }


def apply_state(store, state, now):
    """把校验过的状态覆盖写进沙箱 Store，返回实际写入的字段列表。"""
    state = validate_state(state)
    now = float(now)

    rhythm = store.read("rhythm/state.json", {}) or {}
    if not isinstance(rhythm, dict):
        rhythm = {}
    activity = rhythm.get("activity") if isinstance(rhythm.get("activity"), dict) else {}
    activity = dict(activity)
    touched_rhythm = False

    if "activity" in state:
        activity_id = state["activity"]
        minutes = ACTIVITY_MINUTES.get(activity_id, 30)
        activity.update(
            {
                "id": activity_id,
                "label": ACTIVITY_LABELS.get(activity_id, activity_id),
                "started": int(now),
                "expected_end": int(now) + minutes * 60,
                "with_owner": bool(rhythm.get("with_owner", activity.get("with_owner", False))),
                "deep": activity_id in ("sleep", "nap"),
            }
        )
        touched_rhythm = True
    if "with_owner" in state:
        activity["with_owner"] = state["with_owner"]
        rhythm["with_owner"] = state["with_owner"]
        touched_rhythm = True
    elif "activity" in state:
        rhythm["with_owner"] = bool(activity.get("with_owner"))
        touched_rhythm = True
    if touched_rhythm:
        rhythm["activity"] = activity
        rhythm["updated_at"] = int(now)
        store.write("rhythm/state.json", rhythm)

    if any(name in state for name in ("energy", "desire", "cycle_day")):
        body = store.read("rhythm/body.json", {}) or {}
        if not isinstance(body, dict):
            body = {}
        if "energy" in state:
            body["energy"] = state["energy"]
        if "desire" in state:
            body["libido"] = state["desire"]
        if "cycle_day" in state:
            day = state["cycle_day"]
            body["day"] = day
            body["start"] = int(now) - day * 86400
            body["phase"] = _phase(day, body)
        # 外部直接改体力时把时间戳推到此刻，否则引擎会把这段时间当"流逝"补算
        body["updated_at"] = int(now)
        store.write("rhythm/body.json", body)

    if "mood" in state:
        mood = store.read(MOOD_FILE, {}) or {}
        if not isinstance(mood, dict):
            mood = {}
        baseline = mood.get("baseline")
        if not _is_number(baseline):
            baseline = 0.62
        store.write(
            MOOD_FILE,
            {"value": state["mood"], "baseline": float(baseline), "ts": int(now)},
        )

    if "location" in state or "place" in state:
        now_data = store.read("now.json", {}) or {}
        if not isinstance(now_data, dict):
            now_data = {}
        location = state.get("place") or state.get("location")
        place, room = _location(location)
        now_data.update({"place": place, "room": room, "updated_at": int(now)})
        store.write("now.json", now_data)

    if "weather" in state:
        reality = store.read("reality.json", {}) or {}
        if not isinstance(reality, dict):
            reality = {}
        reality["weather"] = {"text": state["weather"], "desc": state["weather"]}
        reality["updated_at"] = int(now)
        store.write("reality.json", reality)

    if "wallet" in state:
        wallet = store.read("wallet.json", {}) or {}
        if not isinstance(wallet, dict):
            wallet = {}
        wallet["balance"] = state["wallet"]
        wallet.setdefault("currency", "CNY")
        wallet.setdefault("virtual", True)
        wallet["updated_at"] = int(now)
        store.write("wallet.json", wallet)

    if "health" in state:
        health = store.read("health.json", {}) or {}
        if not isinstance(health, dict):
            health = {}
        health.update({
            "status": state["health"],
            "sick": state["health"] in ("sick", "injured", "ill"),
            "updated_at": int(now),
        })
        store.write("health.json", health)

    return [name for name in STATE_FIELDS if name in state]


def jitter_world(store, rng):
    """用注入的 RNG 给示例世界加一点确定性情绪微扰（只影响无 state 覆盖的情绪）。

    调用方必须传 ``random.Random(seed)``；本模块不碰全局 ``random``。
    """
    payload = store.read("emotion/emotion.json", {}) or {}
    if not isinstance(payload, dict):
        return
    block = payload.get("e")
    if not isinstance(block, dict) or not block:
        return
    changed = False
    for name in sorted(block):
        item = block[name]
        if not isinstance(item, dict):
            continue
        try:
            base = float(item.get("i") or 0.0)
        except (TypeError, ValueError):
            base = 0.0
        value = round(_clamp(base + rng.uniform(-EMOTION_JITTER, EMOTION_JITTER)), 3)
        if value != item.get("i"):
            item["i"] = value
            changed = True
    if changed:
        store.write("emotion/emotion.json", payload)


def make_rng(seed):
    """``seed`` -> 注入式 ``random.Random``；``None`` 返回 ``None``。"""
    return None if seed is None else random.Random(seed)
