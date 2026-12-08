#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Portable N-day sandbox for the Companion plugin.

It seeds the plugin's own example world into a ``sandbox_tmp/`` directory,
advances N days with the package's lightweight ``engine``, optionally feeds an
owner timeline, and prints a deterministic summary. The host's production
``data/`` is never opened: the report says ``isolated: true`` and
``prod_data_unchanged: true`` by construction, not by scanning anything.

Run from the plugin root::

    python sandbox/run.py --days 3
    python sandbox/run.py --preset quarrel --days 1
    python sandbox/run.py --profile me.json --timeline me.json --seed 42
    python sandbox/run.py --days 3 --snapshot baseline
    python sandbox/run.py --restore baseline --days 1
    python sandbox/run.py --compare baseline candidate --days 1 --json
    python sandbox/run.py --list-snapshots
    python sandbox/run.py --days 3 --json
    python sandbox/run.py --days 3 --script sandbox/scripts/demo.json
    python sandbox/run.py --days 1 --no-script
    python sandbox/run.py --days 3 --step-minutes 30 --keep

No LLM, no network, no QQ: the sandbox only moves state. A profile's ``start``
plus ``seed`` pins the world down; with a fixed seed the whole report (including
``run_id`` and the scratch path) is reproducible field by field.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time as std_time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TZ = timezone(timedelta(hours=8))
for _entry in (str(HERE), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from engine.seed import seed as seed_world  # noqa: E402
from engine.store import Store  # noqa: E402
from engine.tick import tick  # noqa: E402

try:  # ``python -m sandbox.run`` / tests
    from . import clock as sandbox_clock
    from . import profile as sandbox_profile
    from . import reply as sandbox_reply
    from . import script as sandbox_script
    from . import snapshots as sandbox_snapshots
except ImportError:  # ``python sandbox/run.py``
    import clock as sandbox_clock  # noqa: E402
    import profile as sandbox_profile  # noqa: E402
    import reply as sandbox_reply  # noqa: E402
    import script as sandbox_script  # noqa: E402
    import snapshots as sandbox_snapshots  # noqa: E402

EMOTION_FILE = "emotion/emotion.json"
MOOD_FILE = "mood.json"
BASELINE = 0.62
MAX_SHOWN = 3
LOCK_STALE_SECONDS = 3600

# 便携版没有生产情绪层，这里用一张很小的「关键词 → 事件」表做替身。
# 只影响沙箱状态与剧本判定，不追求生产情绪模型的精度。
EVENT_RULES = (
    ("apology", ("对不起", "抱歉", "我错了")),
    ("coaxed", ("哄", "别生气", "原谅")),
    ("hugged", ("抱抱", "抱一下", "拥抱")),
    ("praised", ("夸", "好看", "厉害", "喜欢你")),
    ("teased", ("逗", "开玩笑")),
    ("upset", ("生气", "讨厌", "别理我")),
    ("tired", ("累", "忙", "困", "难受", "加班")),
    ("back", ("我回来了", "回来了", "到家")),
    ("greet", ("早", "早安", "在吗", "你好", "晚安")),
)

# 事件的轻量情绪增量；``care`` 是「他说累 → 角色心疼」，不直接改情绪。
DELTAS = {
    "apology": {"委屈": -0.04, "恼": -0.02, "开心": 0.02},
    "back": {"开心": 0.06, "失落": -0.01},
    "coaxed": {"恼": -0.04, "委屈": -0.02},
    "greet": {"开心": 0.01},
    "hugged": {"开心": 0.03, "羞": 0.03},
    "praised": {"开心": 0.05, "羞": 0.05},
    "tired": {},
    "upset": {"恼": 0.05, "委屈": 0.03},
}


def _iso(ts: float) -> str:
    """ISO 8601 text in the sandbox timezone (+08:00)."""
    return datetime.fromtimestamp(ts, TZ).isoformat(timespec="seconds")


def _short_time(ts: float) -> str:
    """Short local stamp for the CLI, e.g. ``11-09 19:30``."""
    return datetime.fromtimestamp(ts, TZ).strftime("%m-%d %H:%M")


def _display_path(path) -> str:
    """Plugin-relative when inside the package, else just the file name.

    Config paths are recorded in the report, so never echo the host's absolute
    path (it may contain a user name) and never make two otherwise identical
    experiments differ by where the JSON happened to live.
    """
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except (OSError, ValueError):
        return Path(path).name


def _temp_display(path) -> str:
    """Show a plugin-relative or ``<temp>/...`` path, never the host root."""
    try:
        resolved = Path(path).resolve()
    except OSError:
        return str(path)
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        pass
    try:
        root = Path(tempfile.gettempdir()).resolve()
        return "<temp>/" + resolved.relative_to(root).as_posix()
    except (OSError, ValueError):
        return str(path)


def _resolve_input(value) -> Path:
    """Resolve a CLI path: as given, then relative to the plugin root."""
    path = Path(value).expanduser()
    if path.is_absolute() or path.exists():
        return path
    candidate = ROOT / path
    if candidate.exists():
        return candidate
    return path


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _fmt_value(value) -> str:
    """Human-readable one value for CLI/notes (bool as true/false)."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return "%.2f" % value
    return str(value)


def _mood(store: Store) -> float:
    payload = store.read(MOOD_FILE, {}) or {}
    if not isinstance(payload, dict):
        return BASELINE
    value = payload.get("value")
    if value is None:
        return BASELINE
    try:
        return round(_clamp(float(value)), 3)
    except (TypeError, ValueError):
        return BASELINE


def _emotions(store: Store) -> dict:
    """Read ``emotion/emotion.json`` as ``{name: intensity}``."""
    payload = store.read(EMOTION_FILE, {}) or {}
    block = payload.get("e") if isinstance(payload, dict) else {}
    if not isinstance(block, dict):
        return {}
    result = {}
    for name, item in block.items():
        raw = item.get("i") if isinstance(item, dict) else item
        try:
            result[str(name)] = round(_clamp(float(raw or 0.0)), 3)
        except (TypeError, ValueError):
            result[str(name)] = 0.0
    return result


def _event_kinds(text: str) -> list:
    """Map one owner line onto deterministic event kinds."""
    body = str(text or "")
    kinds = []
    for kind, words in EVENT_RULES:
        if any(word in body for word in words):
            kinds.append(kind)
    if "tired" in kinds:
        # 他说累/忙/困：角色这边先起一个关心事件，供剧本判定「安慰」。
        kinds.append("care")
    return kinds


def _apply_emotion(store: Store, kinds, ts: float) -> dict:
    """Apply the portable event deltas and return the new emotion snapshot."""
    before = _emotions(store)
    deltas: dict = {}
    for kind in kinds:
        for name, delta in DELTAS.get(kind, {}).items():
            deltas[name] = deltas.get(name, 0.0) + float(delta)
    if not deltas:
        return before

    payload = store.read(EMOTION_FILE, {}) or {}
    if not isinstance(payload, dict):
        payload = {}
    block = payload.get("e") if isinstance(payload.get("e"), dict) else {}
    if not isinstance(block, dict):
        block = {}
    for name, delta in deltas.items():
        item = block.get(name)
        if not isinstance(item, dict):
            try:
                base = float(item or 0.0)
            except (TypeError, ValueError):
                base = 0.0
            item = {"i": base, "t": int(ts), "cause": "", "n": 0}
        try:
            base = float(item.get("i") or 0.0)
        except (TypeError, ValueError):
            base = 0.0
        item["i"] = round(_clamp(base + delta), 3)
        item["t"] = int(ts)
        item["cause"] = str(item.get("cause") or (kinds[0] if kinds else "sandbox"))
        try:
            item["n"] = int(item.get("n") or 0) + 1
        except (TypeError, ValueError):
            item["n"] = 1
        block[name] = item
    payload["e"] = block
    payload["ts"] = int(ts)
    store.write(EMOTION_FILE, payload)
    return _emotions(store)


def _feed(store: Store, text: str, ts: float) -> dict:
    """Feed one owner line and return the before/after snapshot row."""
    before = _emotions(store)
    mood_before = _mood(store)
    kinds = _event_kinds(text)
    after = _apply_emotion(store, kinds, ts)
    delta = {
        name: round(after.get(name, 0.0) - before.get(name, 0.0), 3)
        for name in set(before) | set(after)
    }
    positive = round(sum(value for name, value in delta.items() if name in sandbox_script.POSITIVE), 3)
    negative = round(sum(value for name, value in delta.items() if name in sandbox_script.NEGATIVE), 3)
    mood_after = mood_before
    if abs(positive) + abs(negative) > 0.0005:
        value = round(_clamp(mood_before + 0.5 * (positive + negative)), 3)
        if abs(value - mood_before) > 0.0005:
            store.write(MOOD_FILE, {"value": value, "baseline": BASELINE, "ts": int(ts)})
            mood_after = value
    return {
        "at": _iso(ts),
        "at_display": _short_time(ts),
        "text": text,
        "mood_before": mood_before,
        "mood_after": mood_after,
        "emotion_before": before,
        "emotion_after": after,
        "events": kinds,
        # 便携沙箱没有世界采样，命中事件全部来自这句话本身。
        "hits": list(kinds),
    }


def _memory_count(data: Path) -> int:
    path = data / "exports" / "memory_export.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        for key in ("items", "memories", "documents", "entries"):
            value = payload.get(key)
            if isinstance(value, list):
                return len(value)
    return 0


def _timeline_count(data: Path) -> int:
    total = 0
    for path in (data / "timeline").glob("*.jsonl"):
        try:
            total += sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
        except Exception:
            pass
    return total


def _observe(store: Store, data: Path, keys, transitions: int = 0) -> dict:
    """Build the ``observe`` snapshot: only the requested keys, stable order."""
    state = sandbox_profile.read_state(store)
    result = {}
    for key in keys:
        if key == "emotion":
            result[key] = _emotions(store)
        elif key == "mood":
            result[key] = _mood(store)
        elif key == "memory_count":
            result[key] = _memory_count(data)
        elif key == "timeline_count":
            result[key] = _timeline_count(data)
        elif key == "transitions":
            result[key] = int(transitions)
        else:
            result[key] = state.get(key)
    return result


def _emotion_text(values) -> str:
    """Top few emotions as ``开心 0.58 / 羞 0.12`` (``无`` when empty)."""
    items = []
    for name, value in (values or {}).items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number >= 0.01:
            items.append((str(name), number))
    if not items:
        return "无"
    items.sort(key=lambda pair: -pair[1])
    return " / ".join("%s %.2f" % (name, number) for name, number in items[:MAX_SHOWN])


def _observe_text(observed: dict) -> str:
    parts = []
    for key, value in (observed or {}).items():
        if key == "emotion":
            parts.append("emotion %s" % _emotion_text(value))
        elif isinstance(value, dict):
            parts.append("%s %s" % (key, json.dumps(value, ensure_ascii=False)))
        else:
            parts.append("%s %s" % (key, _fmt_value(value)))
    return " ｜ ".join(parts) if parts else "无"


def _changes_text(changes: dict) -> str:
    parts = []
    for name, pair in (changes or {}).items():
        parts.append("%s %s → %s" % (name, _fmt_value(pair.get("before")), _fmt_value(pair.get("after"))))
    return "、".join(parts) if parts else "状态没有变化"


def _entry_label(entry: dict) -> str:
    parts = []
    if entry.get("say"):
        parts.append(entry["say"])
    if entry.get("set"):
        pairs = ["%s=%s" % (name, _fmt_value(value)) for name, value in entry["set"].items()]
        parts.append("set " + "、".join(pairs))
    return "；".join(parts) if parts else "（空）"


def _skip_row(entry: dict, reason: str) -> dict:
    kinds = []
    if entry.get("set"):
        kinds.append("set")
    if entry.get("say"):
        kinds.append("say")
    return {
        "at": _iso(entry["at"]),
        "at_display": _short_time(entry["at"]),
        "kind": "+".join(kinds) or "entry",
        "text": entry.get("say") or "",
        "set": entry.get("set") or {},
        "label": _entry_label(entry),
        "expect": entry.get("expect") or "",
        "reason": reason,
    }


def _fingerprint(seed_value: int, now: float, state: dict, observe_keys, entries) -> str:
    """Stable short hash of one experiment: same config -> same scratch dir."""
    payload = {
        "seed": seed_value,
        "start": round(float(now), 3),
        "state": {key: state[key] for key in sorted(state)},
        "observe": list(observe_keys),
        "timeline": [
            {
                "at": entry["at_text"],
                "say": entry["say"],
                "set": {key: entry["set"][key] for key in sorted(entry["set"])},
                "expect": entry["expect"],
            }
            for entry in entries
        ],
    }
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _acquire_lock(path: Path) -> None:
    """Take an exclusive lock next to the seeded scratch dir.

    Stale locks (older than ``LOCK_STALE_SECONDS``) are removed once. A live
    lock means another process is running the same seeded experiment.
    """
    for attempt in range(2):
        try:
            handle = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = std_time.time() - path.stat().st_mtime
            except OSError:
                age = 0.0
            if attempt == 0 and age > LOCK_STALE_SECONDS:
                try:
                    path.unlink()
                except OSError:
                    pass
                continue
            raise RuntimeError(
                "另一个同 seed 的沙箱正在跑（锁：%s）；等它结束或删掉这个锁" % path
            )
        try:
            os.write(handle, str(os.getpid()).encode("ascii", "ignore"))
        finally:
            os.close(handle)
        return


def _release_lock(path) -> None:
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass


def run(days: int = 1, step_minutes: int = 60, keep: bool = False,
        script_path=None, use_script: bool = True, profile_path=None,
        preset=None, timeline_path=None, observe=None, seed=None,
        snapshot=None, restore=None, force: bool = False) -> dict:
    """Run the sandbox and return the report.

    Args:
        days: Whole days to advance (>= 1).
        step_minutes: Engine step in minutes (5..1440).
        keep: Keep the scratch directory and its ``report.json``.
        script_path: Legacy owner-script JSON (same as ``timeline_path``).
        use_script: ``False`` (``--no-script``) runs the drift only.
        profile_path: Profile JSON (``start`` / ``seed`` / ``state``).
        preset: Built-in preset name or path (profile + timeline + observe).
        timeline_path: Timeline JSON (``say`` / ``set`` entries).
        observe: Comma-separated string or list of observation keys.
        seed: Override the profile seed (integer).

    Returns:
        The report dict printed by the CLI / serialised by ``--json``.

    Raises:
        sandbox_profile.ConfigError: Bad config (CLI exit code 2).
    """
    if days < 1:
        raise sandbox_profile.ConfigError("days 必须 >= 1（收到 %r）" % (days,))
    if step_minutes < 5 or step_minutes > 1440:
        raise sandbox_profile.ConfigError("step-minutes 必须在 5..1440 之间（收到 %r）" % (step_minutes,))
    if timeline_path and script_path:
        raise sandbox_profile.ConfigError("--timeline 与 --script 只能给一个")
    timeline_arg = timeline_path or script_path

    warnings: list = []
    preset_info = None
    if preset:
        preset_info = sandbox_profile.load_preset(preset)
        profile_data = dict(preset_info["profile"])
        timeline_payload = preset_info["timeline"]
        observe_source = preset_info["observe"]
    else:
        profile_data = {
            "start": None,
            "start_ts": None,
            "seed": None,
            "state": {},
            "path": None,
            "source": "none",
        }
        timeline_payload = None
        observe_source = None

    if profile_path:
        profile_data = sandbox_profile.load_profile(_resolve_input(profile_path))
    if seed is not None:
        profile_data = dict(profile_data)
        profile_data["seed"] = sandbox_profile.parse_seed(seed)

    restore_info = None
    restore_path = None
    if restore:
        try:
            restore_path, restore_meta = sandbox_snapshots.load(restore)
        except (FileNotFoundError, ValueError) as exc:
            raise sandbox_profile.ConfigError(str(exc))
        restore_info = {
            "name": sandbox_snapshots.safe_name(restore),
            "path": str(restore_path),
            "meta": restore_meta,
        }
        # A snapshot starts at the same instant and seed as the run that
        # produced it. Explicit --profile/--preset/--seed still wins.
        if not profile_path and not preset and not seed:
            saved = restore_meta.get("meta") or {}
            profile_data = {
                "start": saved.get("start"),
                "start_ts": saved.get("start_ts"),
                "seed": saved.get("seed"),
                "state": {},
                "path": None,
                "source": "snapshot",
            }

    now = profile_data.get("start_ts")
    now = float(now) if now is not None else float(sandbox_clock.time())
    end = now + days * 86400
    seed_value = profile_data.get("seed")
    if seed_value is not None and not profile_data.get("start"):
        warnings.append("给了 seed 但没有固定 start：起点取当前时间，报告不可逐字段复现")

    if observe is not None:
        observe_keys = sandbox_profile.normalise_observe(observe)
    else:
        observe_keys = list(observe_source or sandbox_profile.DEFAULT_OBSERVE)

    timeline_file = None
    timeline_source = "none"
    entries: list = []
    if use_script:
        if timeline_arg:
            timeline_file = _resolve_input(timeline_arg)
            entries = sandbox_script.load(timeline_file, now)
            timeline_source = "file"
        elif timeline_payload is not None:
            preset_name = str(preset_info.get("name") or "")
            timeline_file = preset_info.get("path")
            entries = sandbox_script.parse(
                timeline_payload, now, source="预设 %s 的 timeline" % preset_name
            )
            timeline_source = "preset"
        else:
            timeline_file = _resolve_input(script_path) if script_path else sandbox_script.DEFAULT_SCRIPT
            entries = sandbox_script.load(timeline_file, now)
            timeline_source = "file"
    elif timeline_arg:
        raise sandbox_profile.ConfigError("--no-script 与 --timeline/--script 不能同时用")

    base = None
    lock_path = None
    locked = False
    # Keep scratch data beside the package. The host's user TEMP can be
    # ACL-restricted on Windows (os.replace gets WinError 5); this directory
    # is gitignored and removed after a normal run.
    sandbox_tmp = ROOT / "sandbox_tmp"
    sandbox_tmp.mkdir(parents=True, exist_ok=True)
    try:
        if seed_value is not None:
            tag = "companion_sandbox_seed%d_%s" % (
                seed_value,
                _fingerprint(seed_value, now, profile_data.get("state") or {}, observe_keys, entries),
            )
            base = sandbox_tmp / tag
            lock_path = base.with_name(base.name + ".lock")
            _acquire_lock(lock_path)
            locked = True
            if base.exists():
                shutil.rmtree(base, ignore_errors=True)
            base.mkdir(parents=True, exist_ok=False)
            run_id = "seed%d_%s" % (
                seed_value,
                datetime.fromtimestamp(now, TZ).strftime("%Y%m%d_%H%M%S"),
            )
        else:
            base = Path(tempfile.mkdtemp(prefix="companion_sandbox_", dir=str(sandbox_tmp)))
            run_id = datetime.now(TZ).strftime("%Y%m%d_%H%M%S") + "_" + str(os.getpid())
    except Exception:
        if locked:
            if base is not None:
                shutil.rmtree(base, ignore_errors=True)
            _release_lock(lock_path)
        raise
    data = base / "data"
    previous_now = os.environ.get("DSH_NOW")

    try:
        sandbox_clock.set_now(now)
        if restore_info is not None:
            shutil.copytree(str(restore_path / "data"), str(data), dirs_exist_ok=True)
        else:
            seed_world(str(data), demo=True, now=now)
        store = Store(data)
        rng = sandbox_profile.make_rng(seed_value)
        if rng is not None and restore_info is None:
            sandbox_profile.jitter_world(store, rng)
        if profile_data.get("state"):
            sandbox_profile.apply_state(store, profile_data["state"], now)

        state = store.read("rhythm/state.json", {}) or {}
        activity_before = state.get("activity") if isinstance(state.get("activity"), dict) else {}
        mood_before = _mood(store)
        emotion_before = _emotions(store)
        memory_before = _memory_count(data)
        timeline_before = _timeline_count(data)
        observed_before = _observe(store, data, observe_keys, 0)

        errors: list = []
        dialogue: list = []
        skipped: list = []
        transitions = 0
        fed = 0
        set_applied = 0
        pointer = 0
        steps = max(1, int(days * 24 * 60 / step_minutes))
        for index in range(steps):
            ts = now + (index + 1) * step_minutes * 60
            while pointer < len(entries) and entries[pointer]["at"] <= ts:
                entry = entries[pointer]
                pointer += 1
                if entry["at"] < now or entry["at"] > end:
                    skipped.append(_skip_row(
                        entry,
                        "早于沙箱起点" if entry["at"] < now else "晚于沙箱终点",
                    ))
                    continue
                sandbox_clock.set_now(entry["at"])
                if entry["set"]:
                    state_before = sandbox_profile.read_state(store)
                    mood_at = _mood(store)
                    emotion_at = _emotions(store)
                    applied = True
                    try:
                        sandbox_profile.apply_state(store, entry["set"], entry["at"])
                    except Exception as exc:  # noqa: BLE001
                        applied = False
                        errors.append("set %d: %s: %s" % (entry["index"], type(exc).__name__, exc))
                    state_after = sandbox_profile.read_state(store)
                    changes = {
                        name: {
                            "before": state_before.get(name),
                            "after": state_after.get(name),
                        }
                        for name in entry["set"]
                    }
                    dialogue.append({
                        "at": _iso(entry["at"]),
                        "at_display": _short_time(entry["at"]),
                        "kind": "set",
                        "text": "",
                        "expect": "",
                        "verdict": "已应用" if applied else "错误",
                        "note": _changes_text(changes),
                        "changes": changes,
                        "mood_before": mood_at,
                        "mood_after": _mood(store),
                        "emotion_before": emotion_at,
                        "emotion_after": _emotions(store),
                        "events": [],
                        "hits": [],
                        "index": entry["index"],
                    })
                    if applied:
                        set_applied += 1
                if entry["say"]:
                    try:
                        row = _feed(store, entry["say"], entry["at"])
                    except Exception as exc:  # noqa: BLE001
                        row = {
                            "at": _iso(entry["at"]),
                            "at_display": _short_time(entry["at"]),
                            "text": entry["say"],
                            "mood_before": _mood(store),
                            "mood_after": _mood(store),
                            "emotion_before": _emotions(store),
                            "emotion_after": _emotions(store),
                            "events": [],
                            "hits": [],
                        }
                        errors.append("script %d: %s: %s" % (entry["index"], type(exc).__name__, exc))
                    verdict, note = sandbox_script.judge(
                        entry["expect"], row["emotion_before"], row["emotion_after"],
                        row["events"], row.get("hits"),
                    )
                    reply = sandbox_reply.respond(store, entry["say"], entry["at"])
                    reply_verdict, reply_note = sandbox_script.judge_reply(
                        entry.get("expect_reply"), reply.get("text")
                    )
                    row.update({
                        "kind": "say",
                        "expect": entry["expect"],
                        "verdict": verdict,
                        "note": note,
                        "reply": reply.get("text"),
                        "reply_reason": reply.get("reason"),
                        "expect_reply": entry.get("expect_reply") or [],
                        "reply_verdict": reply_verdict,
                        "reply_note": reply_note,
                        "index": entry["index"],
                    })
                    dialogue.append(row)
                    fed += 1

            sandbox_clock.set_now(ts)
            old_state = store.read("rhythm/state.json", {}) or {}
            old_activity = old_state.get("activity") if isinstance(old_state.get("activity"), dict) else {}
            try:
                tick(store, ts)
            except Exception as exc:  # noqa: BLE001
                errors.append("tick %d: %s: %s" % (index, type(exc).__name__, exc))
            new_state = store.read("rhythm/state.json", {}) or {}
            new_activity = new_state.get("activity") if isinstance(new_state.get("activity"), dict) else {}
            if old_activity.get("started") != new_activity.get("started"):
                transitions += 1

        for entry in entries[pointer:]:
            skipped.append(_skip_row(entry, "超出沙箱步进范围"))

        state = store.read("rhythm/state.json", {}) or {}
        activity_after = state.get("activity") if isinstance(state.get("activity"), dict) else {}
        observed_after = _observe(store, data, observe_keys, transitions)
        report = {
            "run_id": run_id,
            "data_dir": str(data),
            "start": _iso(now),
            "end": _iso(end),
            "days": days,
            "step_minutes": step_minutes,
            "activity_before": activity_before.get("id"),
            "activity_after": activity_after.get("id"),
            "transitions": transitions,
            "mood_before": mood_before,
            "mood_after": _mood(store),
            "emotion_before": emotion_before,
            "emotion_after": _emotions(store),
            "memory_before": memory_before,
            "memory_after": _memory_count(data),
            "timeline_before": timeline_before,
            "timeline_after": _timeline_count(data),
            "preset": preset_info["name"] if preset_info else None,
            "preset_path": _display_path(preset_info["path"]) if preset_info else "",
            "seed": seed_value,
            "restored_from": restore_info["name"] if restore_info else None,
            "snapshot": None,
            "profile": {
                "path": _display_path(profile_data["path"]) if profile_data.get("path") else "",
                "source": profile_data.get("source") or "none",
                "start": _iso(now),
                "state": dict(profile_data.get("state") or {}),
            },
            "observe": list(observe_keys),
            "observations": {"before": observed_before, "after": observed_after},
            "warnings": warnings,
            "script": {
                "path": _display_path(timeline_file) if timeline_file else "",
                "name": Path(timeline_file).name if timeline_file else "",
                "source": timeline_source,
                "default": bool(
                    timeline_file and Path(timeline_file).resolve() == sandbox_script.DEFAULT_SCRIPT.resolve()
                ),
                "entries": len(entries),
                "say_entries": sum(1 for item in entries if item["say"]),
                "set_entries": sum(1 for item in entries if item["set"]),
                "expect_reply_entries": sum(1 for item in entries if item.get("expect_reply")),
                "fed": fed,
                "applied_sets": set_applied,
                "skipped": skipped,
            },
            "dialogue": dialogue,
            # 本包没有生产数据；沙箱只打开 sandbox_tmp 下的目录，这两项是构造保证。
            "isolated": True,
            "prod_files": 0,
            "prod_data_unchanged": True,
            "prod_changed": [],
            "errors": errors,
            "temp_removed": False,
            "report_path": "",
        }
        if snapshot:
            try:
                info = sandbox_snapshots.save(
                    data,
                    snapshot,
                    {
                        "start": _iso(now),
                        "start_ts": now,
                        "seed": seed_value,
                        "preset": preset_info["name"] if preset_info else None,
                    },
                    force=force,
                )
                report["snapshot"] = info
            except (ValueError, FileExistsError) as exc:
                raise sandbox_profile.ConfigError(str(exc))
        if keep:
            report_path = base / "report.json"
            report["report_path"] = str(report_path)
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        if previous_now is None:
            sandbox_clock.clear()
        else:
            sandbox_clock.set_now(previous_now)
        if base is not None and not keep:
            shutil.rmtree(base, ignore_errors=True)
        if locked:
            _release_lock(lock_path)

    report["temp_removed"] = not base.exists()
    return report


def _print_report(report: dict) -> None:
    print("沙箱跑完：%s → %s（%d 天，步长 %d 分钟）" % (
        report["start"], report["end"], report["days"], report["step_minutes"]))
    if report.get("preset"):
        print("预设：%s（种子 %s）" % (report["preset"], report["seed"]))
    elif report.get("seed") is not None:
        print("种子：%s" % report["seed"])
    print("临时目录：%s（%s）" % (
        _temp_display(report["data_dir"]), "已删除" if report["temp_removed"] else "--keep 保留"))
    print("作息：%s → %s，切换 %d 次" % (
        report["activity_before"], report["activity_after"], report["transitions"]))
    print("心情：%.2f → %.2f" % (report["mood_before"], report["mood_after"]))
    print("情绪：%s → %s" % (
        _emotion_text(report["emotion_before"]), _emotion_text(report["emotion_after"])))
    print("观察：%s" % ",".join(report.get("observe") or []))
    print("  初始：%s" % _observe_text(report["observations"]["before"]))
    print("  结束：%s" % _observe_text(report["observations"]["after"]))
    print("记忆：%d → %d；时间线：%d → %d" % (
        report["memory_before"], report["memory_after"],
        report["timeline_before"], report["timeline_after"]))
    script = report["script"]
    if not script["path"]:
        print("剧本：未启用（--no-script），只有角色自己的漂移")
    else:
        label = "预设 %s" % report["preset"] if script["source"] == "preset" else script["name"]
        print("剧本：%s，%d 条（say %d / set %d），喂入 %d 条，干预 %d 次" % (
            label, script["entries"], script["say_entries"], script["set_entries"],
            script["fed"], script["applied_sets"]))
        for row in report["dialogue"]:
            if row.get("kind") == "set":
                print("  %s  [set] %s" % (row["at_display"], row["note"]))
                print("      心情 %.2f → %.2f ｜ 情绪 %s → %s" % (
                    row["mood_before"], row["mood_after"],
                    _emotion_text(row["emotion_before"]), _emotion_text(row["emotion_after"])))
                continue
            print("  %s  %s  [%s]" % (row["at_display"], row["text"], row["verdict"]))
            print("      心情 %.2f → %.2f ｜ 情绪 %s → %s ｜ 事件 %s" % (
                row["mood_before"], row["mood_after"],
                _emotion_text(row["emotion_before"]), _emotion_text(row["emotion_after"]),
                "/".join(row["events"]) or "—"))
            print("      %s" % row["note"])
        if script["skipped"]:
            print("  跳过 %d 条（没喂）：" % len(script["skipped"]))
            for row in script["skipped"]:
                print("    %s  %s（%s）" % (row["at_display"], row.get("label") or row["text"], row["reason"]))
    print("prod_data_unchanged: true")
    print("isolated: true")
    if report["report_path"]:
        print("报告：%s" % _temp_display(report["report_path"]))
    if report["errors"]:
        print("错误 %d 条；首条：%s" % (len(report["errors"]), report["errors"][0]))


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Companion portable sandbox")
    parser.add_argument("--days", type=int, default=1, help="days to advance (>=1)")
    parser.add_argument("--step-minutes", type=int, default=60, help="engine step (5..1440)")
    parser.add_argument("--preset", default=None,
                        help="built-in preset name (daily/away3d/quarrel/preperiod/sick/reunion)")
    parser.add_argument("--profile", default=None, help="profile JSON (start/seed/state)")
    parser.add_argument("--timeline", default=None, help="timeline JSON (say/set entries)")
    parser.add_argument("--script", default=None,
                        help="legacy alias of --timeline (default: sandbox/scripts/demo.json)")
    parser.add_argument("--observe", default=None,
                        help="comma-separated report fields, e.g. activity,emotion,desire,memory_count")
    parser.add_argument("--seed", type=int, default=None, help="override the profile seed")
    parser.add_argument("--no-script", action="store_true", help="do not feed a timeline")
    parser.add_argument("--keep", action="store_true", help="keep the temp data dir + report")
    parser.add_argument("--snapshot", default=None, help="save the resulting world as a named snapshot")
    parser.add_argument("--restore", default=None, help="start from a named snapshot")
    parser.add_argument("--force", action="store_true", help="overwrite an existing snapshot")
    parser.add_argument("--list-snapshots", action="store_true", help="list local snapshots and exit")
    parser.add_argument("--compare", nargs=2, metavar=("A", "B"), default=None,
                        help="run snapshots A and B with the same timeline and compare")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    if args.timeline and args.script:
        parser.error("--timeline 与 --script 只能给一个")
    if args.compare and (args.snapshot or args.restore):
        parser.error("--compare 不能与 --snapshot/--restore 同时用")
    timeline = args.timeline or args.script

    if args.list_snapshots:
        rows = sandbox_snapshots.list_all()
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    if args.compare:
        try:
            a_report = run(
                args.days, args.step_minutes, args.keep,
                timeline_path=timeline, use_script=not args.no_script,
                profile_path=args.profile, preset=args.preset,
                observe=args.observe, seed=args.seed,
                restore=args.compare[0],
            )
            b_report = run(
                args.days, args.step_minutes, args.keep,
                timeline_path=timeline, use_script=not args.no_script,
                profile_path=args.profile, preset=args.preset,
                observe=args.observe, seed=args.seed,
                restore=args.compare[1],
            )
        except sandbox_profile.ConfigError as exc:
            print("SANDBOX CONFIG ERROR: %s" % exc, file=sys.stderr)
            return 2
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            print("SANDBOX FAIL: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
            return 1
        result = {
            "days": args.days,
            "step_minutes": args.step_minutes,
            "a": args.compare[0],
            "b": args.compare[1],
            "compare": sandbox_snapshots.compare_reports(a_report, b_report),
            "prod_data_unchanged": (
                bool(a_report.get("prod_data_unchanged")) and bool(b_report.get("prod_data_unchanged"))
            ),
        }
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            comp = result["compare"]
            print("A/B：%s vs %s（%d 天）" % (args.compare[0], args.compare[1], args.days))
            print("相同：%s" % comp["same"])
            print("差异：%s" % json.dumps(comp["diff"], ensure_ascii=False, indent=2))
            print("prod_data_unchanged: %s" % result["prod_data_unchanged"])
        return 0 if (
            not a_report.get("errors") and not b_report.get("errors")
            and result["prod_data_unchanged"]
        ) else 1

    try:
        report = run(
            args.days,
            args.step_minutes,
            args.keep,
            timeline_path=timeline,
            use_script=not args.no_script,
            profile_path=args.profile,
            preset=args.preset,
            observe=args.observe,
            seed=args.seed,
            snapshot=args.snapshot,
            restore=args.restore,
            force=args.force,
        )
    except sandbox_profile.ConfigError as exc:
        print("SANDBOX CONFIG ERROR: %s" % exc, file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        print("SANDBOX FAIL: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    for warning in report.get("warnings") or []:
        print("注意：%s" % warning, file=sys.stderr)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)
        if report.get("restored_from"):
            print("从快照恢复：%s" % report["restored_from"])
        if report.get("snapshot"):
            print("快照已保存：%s" % report["snapshot"]["name"])
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
