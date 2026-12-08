#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主人剧本（timeline）：解析、校验、判定期望。给 ``sandbox/run.py`` 用。

timeline 是一个 JSON 数组。每条至少有 ``at``，外加 ``say`` 和/或 ``set``::

    [
      {"at": "+0m",  "set": {"energy": 0.2}},
      {"at": "+30m", "say": "我回来了", "expect": "情绪变好"},
      {"at": "2026-11-10T08:00", "say": "早", "expect": "打招呼"}
    ]

- ``say``（旧写法 ``text`` 仍然兼容）= 主人说话，走现有情绪入口；
- ``set`` = 直接改角色的状态，字段白名单与 profile 完全一致（``profile.py``）；
- 同一条可以既 ``set`` 又 ``say``：先改状态，再喂这句话；
- ``at`` 支持 ISO 8601（``2026-11-09T19:30``；不带时区按 +08:00 算），
  也支持相对沙箱起点的 ``+4h30m`` / ``+1d2h`` / ``+90m`` / ``+0m``。

``expect`` 是自由文字，:func:`judge` 把它归到几条能算的判据上，给出
``PASS`` / ``差异`` / ``未判``。**不符只记差异，不算失败**：这里测的是
"会不会因为这句话变"，不是"答得对不对"。

本模块只做 JSON 解析和情绪快照的加减法：不 import 生产状态模块、不调 LLM、
不发 QQ、不碰 ``data/``。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:  # ``python -m sandbox...`` / 包内测试
    from .profile import ConfigError, validate_state
except ImportError:  # ``python sandbox/run.py``
    from profile import ConfigError, validate_state  # noqa: E402

TZ = timezone(timedelta(hours=8))
DEFAULT_SCRIPT = Path(__file__).resolve().parent / "scripts" / "demo.json"
ENTRY_KEYS = ("at", "expect", "expect_reply", "say", "set", "text")

POSITIVE = ("开心", "羞", "得意")
NEGATIVE = ("恼", "委屈", "失落", "怕")
# 安慰类事件：哄 / 道歉 / 抱 / 照顾 /（他说累 → 心疼，接着就是关心）
SOOTHE_KINDS = ("coaxed", "apology", "hugged", "care", "aftercare", "worry")
CALM_TOLERANCE = 0.05

# 期望 → 判据；先匹配"变差"，否则「不开心」会被「开心」抢走
RULES = (
    ("平稳", ("平稳", "不变", "平静", "没变化", "没反应")),
    ("变差", ("变差", "变坏", "生气", "恼", "委屈", "难过", "失落", "不开心")),
    ("安慰", ("安慰", "关心", "哄", "心疼", "体贴", "安抚")),
    ("变好", ("变好", "开心", "高兴", "回暖", "亲近", "撒娇", "暖和")),
    ("招呼", ("打招呼", "招呼", "搭理", "回应")),
)

_OFFSET = re.compile(r"^(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?$")


def _offset(seconds_text: str) -> float:
    """Parse the body of a relative ``at`` (``4h30m``) into seconds.

    Args:
        seconds_text: Text after the leading ``+``.

    Returns:
        Offset in seconds.

    Raises:
        ValueError: When the text is not ``[Nd][Nh][Nm]``.
    """
    match = _OFFSET.match(seconds_text.strip())
    if not match or not any(match.groups()):
        raise ValueError(
            "at 相对时间写成 +4h30m / +1d2h / +90m（收到 +%s）" % seconds_text
        )
    days, hours, minutes = (int(part or 0) for part in match.groups())
    return float(days * 86400 + hours * 3600 + minutes * 60)


def parse_at(value, start: float) -> float:
    """Turn one ``at`` value into an absolute epoch second.

    Args:
        value: ISO 8601 text, or ``+[Nd][Nh][Nm]`` relative to ``start``.
        start: Sandbox start (epoch seconds).

    Returns:
        Absolute epoch second.

    Raises:
        ValueError: When ``at`` is empty or unparsable.
    """
    text = str(value or "").strip()
    if not text:
        raise ValueError("at 不能为空")
    if text.startswith("+"):
        return float(start) + _offset(text[1:])
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("at 既不是 ISO 8601 也不是 +4h30m：%s" % text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=TZ)
    return stamp.timestamp()


def parse(payload, start: float, source="timeline") -> list:
    """校验一个 timeline 数组并按时间排序。

    Args:
        payload: Already-decoded JSON array.
        start: Sandbox start (epoch seconds), for relative ``at``.
        source: Label used in error messages (file name / preset name).

    Returns:
        List of ``{"at": float, "at_text": str, "text": str, "say": str,
        "set": dict, "expect": str, "index": int}``, sorted by ``(at, index)``.

    Raises:
        ConfigError: When the array or one entry is invalid.
    """
    if not isinstance(payload, list):
        raise ConfigError(
            "%s 顶层必须是数组，例如 [{\"at\": \"+30m\", \"say\": \"我回来了\"}]" % source
        )
    entries = []
    for index, item in enumerate(payload):
        where = "%s 第 %d 条" % (source, index + 1)
        if not isinstance(item, dict):
            raise ConfigError("%s 不是对象" % where)
        unknown = [key for key in item if key not in ENTRY_KEYS]
        if unknown:
            raise ConfigError(
                "%s 不支持的键 %s；只支持：%s"
                % (where, "、".join(repr(str(key)) for key in unknown), "、".join(ENTRY_KEYS))
            )
        at_text = str(item.get("at") or "").strip()
        if not at_text:
            raise ConfigError("%s 缺 at" % where)
        try:
            stamp = parse_at(at_text, start)
        except ValueError as exc:
            raise ConfigError("%s：%s" % (where, exc))

        say = item.get("say")
        if "text" in item:
            text = item.get("text")
            if say is not None and say != text:
                raise ConfigError("%s 同时写了 say 和 text，且内容不一致" % where)
            say = text
        if say is not None:
            if not isinstance(say, str):
                raise ConfigError("%s 的 say 必须是字符串（收到 %r）" % (where, say))
            say = say.strip()
            if not say:
                raise ConfigError("%s 的 say/text 不能为空" % where)

        set_payload = item.get("set")
        if set_payload is not None:
            if not isinstance(set_payload, dict):
                raise ConfigError("%s 的 set 必须是对象（字段 → 新值）" % where)
            if not set_payload:
                raise ConfigError("%s 的 set 不能为空" % where)
            set_payload = validate_state(set_payload, "%s 的 set" % where)

        if not say and set_payload is None:
            raise ConfigError("%s 至少要有一个 say/text 或 set" % where)

        expect = item.get("expect")
        if expect is not None and not isinstance(expect, str):
            raise ConfigError("%s 的 expect 必须是字符串" % where)
        expect = (expect or "").strip()
        if expect and not say:
            raise ConfigError("%s 是 set 干预，不支持 expect" % where)

        expect_reply = item.get("expect_reply")
        if expect_reply is not None:
            if isinstance(expect_reply, str):
                expect_reply = [expect_reply]
            if not isinstance(expect_reply, list) or not all(
                isinstance(token, str) and token.strip() for token in expect_reply
            ):
                raise ConfigError("%s 的 expect_reply 必须是字符串或字符串数组" % where)
            if not say:
                raise ConfigError("%s 是 set 干预，不支持 expect_reply" % where)
            expect_reply = [token.strip() for token in expect_reply]
        else:
            expect_reply = []

        entries.append(
            {
                "at": stamp,
                "at_text": at_text,
                "text": say or "",
                "say": say or "",
                "set": set_payload or {},
                "expect": expect,
                "expect_reply": expect_reply,
                "index": index,
            }
        )
    entries.sort(key=lambda row: (row["at"], row["index"]))
    return entries


def load(path, start: float) -> list:
    """Read and validate a timeline file, sorted by time.

    The file is a JSON array; JSONL (one entry per line) is accepted too.

    Args:
        path: Timeline path (``str`` or ``Path``).
        start: Sandbox start (epoch seconds), for relative ``at``.

    Returns:
        Same shape as :func:`parse`.

    Raises:
        ConfigError: When the file is missing, not JSON, or an entry is invalid.
    """
    script = Path(path)
    try:
        text = script.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ConfigError("剧本不存在：%s" % script)
    except OSError as exc:
        raise ConfigError("读不了剧本（%s）：%s" % (script, exc))
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        try:
            payload = [json.loads(line) for line in lines]
        except json.JSONDecodeError:
            raise ConfigError("剧本不是合法 JSON（%s）：%s" % (script.name, exc))
    return parse(payload, start, source=script.name)


def _delta(before: dict, after: dict) -> dict:
    """Per-emotion change between two snapshots (rounded)."""
    names = set(before or {}) | set(after or {})
    return {
        name: round(float((after or {}).get(name) or 0.0) - float((before or {}).get(name) or 0.0), 3)
        for name in names
    }


def _side(delta: dict, names) -> float:
    """Sum of the changes limited to ``names`` (rounded)."""
    return round(sum(value for name, value in delta.items() if name in names), 3)


def _rule(expect: str) -> str:
    """Map free-text ``expect`` onto a rule name ("" when unknown)."""
    body = str(expect or "")
    for name, words in RULES:
        if any(word in body for word in words):
            return name
    return ""


def _fmt(value: float) -> str:
    """Signed two-decimal text, e.g. ``+0.15``."""
    return "%+.2f" % value


def judge_reply(expected, actual: str) -> tuple:
    """Check whether any expected token appears in the portable reply."""
    tokens = [str(item).strip() for item in (expected or []) if str(item).strip()]
    if not tokens:
        return "未判", "未设置 expect_reply"
    body = str(actual or "")
    hit = [token for token in tokens if token in body]
    if hit:
        return "PASS", "命中回复词：%s" % "、".join(hit)
    return "差异", "回复未命中：%s" % "、".join(tokens)


def judge(expect, before: dict, after: dict, events, hits=None) -> tuple:
    """把一次喂入判成 PASS / 差异 / 未判，并给一句人话说明。

    判据（全部只看情绪快照的差，不看回复内容）：

    - 情绪变好：正向增量 − 负向增量 > 0.01；
    - 情绪变差：负向增量 − 正向增量 > 0.01；
    - 关心/安慰：出现安慰类事件且负向没涨，或负向下降 > 0.01；
    - 平稳：每条情绪变化都 ≤ 0.05；
    - 打招呼：要看角色怎么回，沙箱不调 LLM → **未判**；
    - 认不出来的期望 → **未判**。

    Args:
        expect: Free-text expectation from the script.
        before: Emotion name -> intensity before feeding.
        after: Emotion name -> intensity after feeding.
        events: Event kinds fired by this message (list of str).
        hits: Event kinds that came from the words themselves (not from world
            sampling); used to tell「这句话没入口」和「这句话被别的事压住」.

    Returns:
        ``(verdict, note)``; verdict is ``PASS`` / ``差异`` / ``未判``.
    """
    rule = _rule(expect)
    delta = _delta(before, after)
    pos = _side(delta, POSITIVE)
    neg = _side(delta, NEGATIVE)
    kinds = [str(kind) for kind in (events or []) if kind]
    hits = [str(kind) for kind in (hits or []) if kind]
    text = expect or "（未填期望）"
    if not rule:
        return "未判", "期望「%s」不在自动判定表里（可写：情绪变好/情绪变差/关心/安慰/平稳）" % text
    if rule == "招呼":
        return "未判", "「%s」要看角色怎么回；沙箱不调 LLM，这条判不了，只记录情绪" % text
    if rule == "平稳":
        top = max([abs(value) for value in delta.values()] or [0.0])
        if top <= CALM_TOLERANCE:
            return "PASS", "情绪基本没动（最大变化 %.2f，%d 个事件）" % (top, len(kinds))
        return "差异", "情绪动了 %.2f（> %.2f 才算平稳）" % (top, CALM_TOLERANCE)
    if rule == "变好":
        if pos - neg > 0.01:
            return "PASS", "正向 %s / 负向 %s → 变好" % (_fmt(pos), _fmt(neg))
        return "差异", "正向 %s / 负向 %s → 没变好（负向变化更大）" % (_fmt(pos), _fmt(neg))
    if rule == "变差":
        if neg - pos > 0.01:
            return "PASS", "负向 %s / 正向 %s → 变差" % (_fmt(neg), _fmt(pos))
        return "差异", "负向 %s / 正向 %s → 没有变差" % (_fmt(neg), _fmt(pos))
    soothe = [kind for kind in kinds if kind in SOOTHE_KINDS]
    if neg < -0.01:
        return "PASS", "负向 %s（已经下去）" % _fmt(neg)
    if soothe and neg <= 0.01:
        return "PASS", "安慰类事件 %s，负向 %s" % (soothe, _fmt(neg))
    if soothe:
        return "差异", "哄/道歉生效了（%s），但负向净 %s：同一句还顶上来别的事" % ("/".join(soothe), _fmt(neg))
    if not hits:
        tail = "，实际事件 %s 来自世界采样" % "/".join(kinds) if kinds else ""
        return "差异", (
            "这句话没有命中情绪入口（负向 %s）；当前沙箱只认少量关键词"
            "（夸/道歉/哄/抱/逗/闹/累/忙/困）%s" % (_fmt(neg), tail)
        )
    return "差异", "命中了 %s，但没有安慰类事件（负向 %s）" % ("/".join(hits), _fmt(neg))
