# -*- coding: utf-8 -*-
"""Validated, backed-up edits of the six persona templates.

The administrator UI talks to these pure functions. The engine itself still
only reads JSON files; this module merely checks a candidate before replacing
the user copy, so a typo cannot leave a half-saved template behind.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import template as persona_templates

MAX_BYTES = 256 * 1024
# All six tables are editable. proactive.json configures the built-in
# proactive private-message service (main.py + engine/proactive_service.py).
EDITABLE = tuple(persona_templates.FILES)


class InvalidTemplate(ValueError):
    """A proposed template is not valid JSON of the expected shape."""


def _user_file(plugin_dir, name):
    return Path(plugin_dir) / "persona" / f"{name}.json"


def _safe_name(name):
    if name not in EDITABLE:
        raise InvalidTemplate("未知的模板")
    return name


def _kind(value):
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "null"


def _check(name, value, default, path):
    """Check known fields against the built-in default of the same name."""
    if _kind(value) != _kind(default):
        raise InvalidTemplate(f"{name}{path} 应该是{_kind(default)}，收到的是{_kind(value)}")
    if isinstance(default, dict):
        for key, child in value.items():
            if key.startswith("_"):
                continue
            if key not in default:
                if default:
                    raise InvalidTemplate(f"{name}{path}.{key} 不是有效的配置项（可能拼错了）")
                continue  # open maps such as effects keyed by the user's emotion names
            _check(name, child, default[key], f"{path}.{key}")
    elif isinstance(default, list) and default and isinstance(value, list):
        for index, child in enumerate(value):
            if _kind(child) not in ("string", "object", "number", "bool"):
                raise InvalidTemplate(f"{name}{path}[{index}] 的类型不支持")
            if isinstance(default[0], dict) and not isinstance(child, dict):
                raise InvalidTemplate(f"{name}{path}[{index}] 应该是一条对象记录")


def validate(name, data):
    """Raise InvalidTemplate unless *data* is a sensible override for *name*."""
    _safe_name(name)
    if not isinstance(data, dict):
        raise InvalidTemplate("模板必须是一个 JSON 对象")
    try:
        encoded = json.dumps(data, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise InvalidTemplate(f"不能写成 JSON：{exc}") from None
    if len(encoded.encode("utf-8")) > MAX_BYTES:
        raise InvalidTemplate("模板太大（上限 256 KB）")
    _check(name, data, persona_templates.DEFAULTS[name], "")
    if name == "body" and isinstance(data.get("schedule"), dict):
        enabled = data["schedule"].get("enabled", True)
        if not isinstance(enabled, bool):
            raise InvalidTemplate("body.schedule.enabled 必须是 true 或 false")
        items = data["schedule"].get("items")
        if not isinstance(items, list) or (enabled and not items):
            raise InvalidTemplate("开启日程时 body.schedule.items 至少要有一条作息；要清空请先关闭 enabled")
        seen = set()
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise InvalidTemplate(f"body.schedule.items[{index}] 应该是一条作息对象")
            start = item.get("start")
            if not isinstance(start, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", start):
                raise InvalidTemplate(f"body.schedule.items[{index}].start 要写成 HH:MM（00:00–23:59）")
            if start in seen:
                raise InvalidTemplate(f"body.schedule.items 里有两个 {start}，每个开始时间只能出现一次")
            seen.add(start)
            aid = item.get("id")
            if not isinstance(aid, str) or not re.fullmatch(r"[\w-]{1,32}", aid):
                raise InvalidTemplate(f"body.schedule.items[{index}].id 只能用中文、字母、数字、下划线或连字符（不能有空格）")
            if not isinstance(item.get("label"), str) or not item["label"].strip():
                raise InvalidTemplate(f"body.schedule.items[{index}].label 不能为空")
            unknown = {key for key in item if not key.startswith("_")} - {
                "start", "id", "label", "location", "map_place", "away", "energy_per_hour", "energy_on_enter"}
            if unknown:
                raise InvalidTemplate(f"body.schedule.items[{index}] 有无效字段：{'、'.join(sorted(unknown))}")
            if not isinstance(item.get("location"), str) or not item["location"].strip():
                raise InvalidTemplate(f"body.schedule.items[{index}].location 不能为空（写活动所在场景名）")
            if "map_place" in item and not isinstance(item["map_place"], str):
                raise InvalidTemplate(f"body.schedule.items[{index}].map_place 必须是文字（留空也行）")
            if not isinstance(item.get("away"), bool):
                raise InvalidTemplate(f"body.schedule.items[{index}].away 必须是 true 或 false")
            for field in ("energy_per_hour", "energy_on_enter"):
                value = item.get(field)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise InvalidTemplate(f"body.schedule.items[{index}].{field} 必须是数字")
                if not -10 <= value <= 10:
                    raise InvalidTemplate(f"body.schedule.items[{index}].{field} 超出合理范围（-10～10）")
    if name == "body" and isinstance(data.get("world"), dict):
        home_name = data["world"].get("home_name")
        if home_name is not None and (not isinstance(home_name, str) or not home_name.strip()):
            raise InvalidTemplate("body.world.home_name 不能为空（例如 家、基地、工坊）")
        places = data["world"].get("places")
        if places is not None:
            if not isinstance(places, list):
                raise InvalidTemplate("body.world.places 应该是地点列表")
            for index, place in enumerate(places):
                if not isinstance(place, dict) or not isinstance(place.get("name"), str) or not place["name"].strip():
                    raise InvalidTemplate(f"body.world.places[{index}].name 不能为空")
                for key in ("address", "district"):
                    if place.get(key) is not None and not isinstance(place[key], str):
                        raise InvalidTemplate(f"body.world.places[{index}].{key} 必须是文字")
                lat, lon = place.get("latitude"), place.get("longitude")
                if lat is not None and (isinstance(lat, bool) or not isinstance(lat, (int, float)) or not -90 <= lat <= 90):
                    raise InvalidTemplate(f"body.world.places[{index}].latitude 必须是 -90～90 的数字或 null")
                if lon is not None and (isinstance(lon, bool) or not isinstance(lon, (int, float)) or not -180 <= lon <= 180):
                    raise InvalidTemplate(f"body.world.places[{index}].longitude 必须是 -180～180 的数字或 null")
    if name == "hobbies" and isinstance(data.get("projects"), list):
        for index, project in enumerate(data["projects"]):
            if not isinstance(project, dict):
                raise InvalidTemplate(f"hobbies.projects[{index}] 应该是一个项目对象")
            for field in ("id", "activity_id", "name"):
                if not isinstance(project.get(field), str) or not project[field].strip():
                    raise InvalidTemplate(f"hobbies.projects[{index}].{field} 不能为空")
            for field in ("id", "activity_id"):
                if not re.fullmatch(r"[\w-]{1,32}", project[field]):
                    raise InvalidTemplate(f"hobbies.projects[{index}].{field} 只能用中文、字母、数字、下划线或连字符（不能有空格）")
            steps = project.get("steps")
            if not isinstance(steps, list) or not steps or any(not isinstance(step, str) or not step.strip() for step in steps):
                raise InvalidTemplate(f"hobbies.projects[{index}].steps 至少要有一行非空步骤")
            minutes = project.get("minutes_per_step")
            if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not math.isfinite(minutes) or minutes <= 0:
                raise InvalidTemplate(f"hobbies.projects[{index}].minutes_per_step 必须是正数")


def snapshot(plugin_dir, pkg_dir):
    """Return the effective editable content of every table and its source."""
    files = {}
    warnings = []
    for name in EDITABLE:
        user = _user_file(plugin_dir, name)
        packaged = Path(pkg_dir) / f"{name}.json"
        source = user if user.is_file() else packaged
        try:
            data = json.loads(source.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except Exception as exc:  # noqa: BLE001
            if source == user:
                warnings.append(f"{name}.json 读取失败，已显示默认值：{exc}")
                source = packaged
                data = json.loads(source.read_text(encoding="utf-8-sig"))
            else:
                raise InvalidTemplate(f"打包的 {name}.json 无法读取") from exc
        files[name] = {"data": data, "source": "user" if source == user else "default"}
    return {"files": files, "warnings": warnings}


def _candidate(plugin_dir, pkg_dir, edits, reset):
    """Build the six proposed files from the current state plus the edits."""
    out = {}
    for name in EDITABLE:
        user = _user_file(plugin_dir, name)
        packaged = Path(pkg_dir) / f"{name}.json"
        if name in reset:
            path = packaged
        elif name in edits:
            out[name] = edits[name]
            continue
        elif user.is_file():
            path = user
        else:
            path = packaged
        try:
            out[name] = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:  # noqa: BLE001
            if path == user:
                out[name] = json.loads(packaged.read_text(encoding="utf-8-sig"))
            else:
                raise InvalidTemplate(f"{name}.json 无法解析：{exc}") from None
    return out


def validate_all(candidate):
    """Validate every file together, including the default-merged views."""
    for name, data in candidate.items():
        validate(name, data)
    merged = {name: persona_templates._merge(persona_templates.DEFAULTS[name], data)
              for name, data in candidate.items()}
    # The same accessors the engines use; a failure here means a shape is wrong.
    for name, data in merged.items():
        persona_templates.resolve_name({}, {name: data})
        persona_templates.pronoun({name: data})
        persona_templates.gender({name: data})
        persona_templates.cycle_enabled({name: data})
    return merged


def apply(plugin_dir, pkg_dir, edits=None, reset=None):
    """Validate, back up the user's current files, then save atomically.

    ``edits`` maps table name -> JSON object; ``reset`` is a list of table names
    whose user override should be removed (the packaged default takes over).
    Nothing is written unless every proposed table validates.
    """
    edits = dict(edits or {})
    reset = list(reset or [])
    if not edits and not reset:
        raise InvalidTemplate("没有要保存的修改")
    for name in list(edits) + reset:
        _safe_name(name)
    if set(edits) & set(reset):
        raise InvalidTemplate("同一张表不能既保存又重置")
    candidate = _candidate(plugin_dir, pkg_dir, edits, reset)
    for name in edits:
        validate(name, edits[name])
    validate_all(candidate)

    user_dir = Path(plugin_dir) / "persona"
    backup = ""
    existing = [user_dir / f"{name}.json" for name in EDITABLE]
    existing = [path for path in existing if path.is_file()]
    if existing:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        folder = Path(plugin_dir) / "persona_backups" / stamp
        folder.mkdir(parents=True, exist_ok=False)
        for path in existing:
            shutil.copy2(path, folder / path.name)
        backup = str(folder)
    user_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, data in edits.items():
        target = user_dir / f"{name}.json"
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, target)
        written.append(name)
    for name in reset:
        target = user_dir / f"{name}.json"
        if target.is_file():
            target.unlink()
    return {"saved": sorted(written), "reset": sorted(reset), "backup": backup}
