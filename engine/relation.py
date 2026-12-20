# -*- coding: utf-8 -*-
"""Template-driven relationship: promises, keeping/breaking them, sulking, making up.

Mechanics live here; what counts as a promise, how long it lasts, how many
rounds a sulk may run and what counts as an apology all come from
``templates/persona/relation.json`` (``broken`` mood/emotion costs included).

Promise lifecycle
-----------------
Each promise in ``relation.json`` is a dict with a stable ``id`` and a
``status``::

    {"id": "p1a2b3c4", "text": "...", "created": 1700000000, "due": 1700080000,
     "status": "open" | "done" | "cancelled" | "broken",
     "done": false, "resolved_at": ..., ...}

``done`` is kept for backwards compatibility with older state files and means
"closed" (it is true for done/cancelled/broken, false only while open).
Older state files without ``status``/``id`` are migrated on read: ``done`` +
``broken_at`` becomes broken, ``done`` alone becomes done, everything else is
open.  Only an open promise can be closed; once done/cancelled/broken it never
comes back and never turns into a broken promise later.

Public API
----------
- :func:`observe` — one owner message: record a new promise (if it contains a
  template promise cue and is not a completion/cancellation), mark the matching
  open promise done/cancelled when the message clearly says it was fulfilled /
  the speaker made progress / it is cancelled, and let an apology clear a sulk.
- :func:`resolve_promise` / :func:`mark_done` / :func:`mark_cancelled` — reliable
  host-callable API to close a promise explicitly (by id, exact text/index, or
  the latest open one when omitted).
- :func:`parse_due` / :func:`parse_time` / :func:`parse_explicit_time` — parse
  Chinese explicit times (今天/明天/后天/今晚/周末/周五… with optional clock)
  into a local-timezone timestamp; unparseable text falls back to
  ``promise.default_hours``.
- :func:`check_broken` — close overdue open promises as broken and apply the
  template's mood/emotion cost and sulk state.
- :func:`note_owner_message` — count sulk rounds using ``sulk.max_rounds``.
- :func:`open_promises` / :func:`sulk_active` — read helpers.
"""

from __future__ import annotations

import math
import re
import time
import uuid
from datetime import datetime, timedelta

from . import emotion
from .store import Store
from .template import DEFAULTS, mood_config

STATUS_OPEN = "open"
STATUS_DONE = "done"
STATUS_CANCELLED = "cancelled"
STATUS_BROKEN = "broken"
_CLOSED_STATUSES = (STATUS_DONE, STATUS_CANCELLED, STATUS_BROKEN)


def _spec(templates) -> dict:
    """Pick the relation spec out of loaded templates.

    Args:
        templates: Result of :func:`engine.template.load`, or None.

    Returns:
        Relation spec dict (never None).
    """
    if isinstance(templates, dict):
        spec = templates.get("relation")
        if isinstance(spec, dict):
            return spec
    return DEFAULTS["relation"]


def _default_hours(promise_spec: dict) -> float:
    """Read ``promise.default_hours`` defensively (fallback 24 hours)."""
    try:
        hours = float((promise_spec or {}).get("default_hours") or 24)
    except (TypeError, ValueError):
        hours = 24.0
    if not math.isfinite(hours) or hours <= 0:
        hours = 24.0
    return hours


# ---------------------------------------------------------------------------
# Chinese explicit-time parsing (local timezone, Python 3.8 compatible)
# ---------------------------------------------------------------------------

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_NUM_CHARS = "0-9零〇一二两三四五六七八九十"

_DAY_RE = re.compile(
    r"(?P<day>大后天|后天|明天|明日|明晚|明早|今天|今日|今晚|今夜|今早|"
    r"这周末|这个周末|下周末|周末|"
    r"下(?:个)?(?:周|星期|礼拜)[一二三四五六日天]|"
    r"(?:本|这)(?:个)?(?:周|星期|礼拜)[一二三四五六日天]|"
    r"(?:周|星期|礼拜)[一二三四五六日天])"
)
_PERIOD_RE = re.compile(r"(?P<period>凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚间|夜里|夜晚)")
_COLON_RE = re.compile(r"(?<!\d)(?P<h>\d{1,2})\s*[:：]\s*(?P<m>\d{2})(?!\d)")
_DIAN_RE = re.compile(
    r"(?<![" + _NUM_CHARS + r"])(?P<h>[" + _NUM_CHARS + r"]{1,3})\s*[点时時]"
    r"(?:\s*(?P<tail>半|一刻|三刻|整|[" + _NUM_CHARS + r"]{1,3}\s*分?))?"
)

_WEEKDAY_NUM = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7,
}
# Deadline (hour, minute) for a period given without an explicit clock.
_PERIOD_DEADLINES = {
    "凌晨": (6, 0), "清晨": (12, 0), "早上": (12, 0), "早晨": (12, 0),
    "上午": (12, 0), "中午": (14, 0), "下午": (18, 0), "傍晚": (20, 0),
    "晚上": (23, 59), "晚间": (23, 59), "夜里": (23, 59), "夜晚": (23, 59),
}
# Characters that turn "一点" into "a little" rather than 1 o'clock.
_NOT_OCLOCK_PREFIX = set("有差快慢多少高低大小好早晚近远离久长短亮暗冷热轻重硬软贵")
_NOT_OCLOCK_SUFFIX = set("点儿滴也都不没累困饿冷热")


def _num(token) -> int | None:
    """Parse an Arabic or simple Chinese numeral (0-99; 十/二十/二十三…)."""
    token = str(token or "").strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_DIGITS.get(left) if left else 1
        ones = _CN_DIGITS.get(right) if right else 0
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    if len(token) == 1:
        return _CN_DIGITS.get(token)
    value = 0
    for ch in token:
        digit = _CN_DIGITS.get(ch)
        if digit is None:
            return None
        value = value * 10 + digit
    return value


def _parse_dian(text: str, match):
    """Parse one ``八点半``-style match; return ``(hour, minute)`` or None."""
    hour = _num(match.group("h"))
    if hour is None or not (0 <= hour <= 24):
        return None
    token = match.group("h").strip()
    if token == "一":
        before = text[match.start() - 1] if match.start() > 0 else ""
        after = text[match.end():match.end() + 1]
        if before in _NOT_OCLOCK_PREFIX or after in _NOT_OCLOCK_SUFFIX:
            return None
    tail = (match.group("tail") or "").strip()
    minute = 0
    if tail in ("半",):
        minute = 30
    elif tail == "一刻":
        minute = 15
    elif tail == "三刻":
        minute = 45
    elif tail in ("", "整"):
        minute = 0
    else:
        tail = tail[:-1].strip() if tail.endswith("分") else tail
        parsed = _num(tail)
        if parsed is None or not (0 <= parsed <= 59):
            return None
        minute = parsed
    if hour == 24 and minute != 0:
        return None
    return hour, minute


def _clock_from_text(text: str):
    """Return ``(hour, minute)`` for the first explicit clock in text, or None."""
    colon = _COLON_RE.search(text)
    if colon:
        hour = int(colon.group("h"))
        minute = int(colon.group("m"))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    for match in _DIAN_RE.finditer(text):
        parsed = _parse_dian(text, match)
        if parsed is not None:
            return parsed
    return None


def _parse_explicit_at(text: str, now: float):
    """Parse a Chinese time expression to a local timestamp, or None.

    Supported: 今天/明天/后天/大后天/今晚/明早/明晚/周末/这周末/下周末/
    周五/星期五/礼拜五/本周五/下周五/这周五, optionally with
    早上/上午/中午/下午/晚上/凌晨 and a clock like ``8点``/``八点半``/``20:30``.
    Day-only expressions are due at the end of that day (23:59:59 local);
    period-only ones use a sensible deadline for the period.  A parsed time in
    the past is rolled to the next occurrence for bare weekdays/clocks, or
    rejected (so the caller falls back to ``default_hours``) for a fixed
    "今天/这周五" that has already passed.  Never returns a time <= now.
    """
    text = str(text or "").strip()
    if not text:
        return None
    now_dt = datetime.fromtimestamp(now)
    today = now_dt.date()

    day_match = _DAY_RE.search(text)
    day_token = day_match.group("day") if day_match else ""
    period_match = _PERIOD_RE.search(text)
    period = period_match.group("period") if period_match else ""
    implicit_period = ""
    if not period:
        if day_token in ("今晚", "今夜", "明晚"):
            implicit_period = "晚上"
        elif day_token in ("今早", "明早"):
            implicit_period = "早上"
    clock = _clock_from_text(text)

    if not day_token and not period and clock is None:
        return None

    roll = ""  # "" (fixed), "week" (next week if passed), "day" (tomorrow if passed)
    if day_token:
        if day_token in ("今天", "今日", "今晚", "今夜", "今早"):
            date = today
        elif day_token in ("明天", "明日", "明晚", "明早"):
            date = today + timedelta(days=1)
        elif day_token == "后天":
            date = today + timedelta(days=2)
        elif day_token == "大后天":
            date = today + timedelta(days=3)
        elif day_token in ("周末", "这周末", "这个周末"):
            date = today + timedelta(days=(6 - today.weekday()) % 7)  # this/upcoming Sunday
            roll = "week" if day_token == "周末" else ""
        elif day_token == "下周末":
            sunday = today + timedelta(days=(6 - today.weekday()) % 7)
            date = sunday + timedelta(days=7)
        else:
            weekday = _WEEKDAY_NUM.get(day_token[-1])
            if weekday is None:
                return None
            monday = today - timedelta(days=today.weekday())
            if day_token.startswith("下"):
                date = monday + timedelta(days=7 + weekday - 1)
            elif day_token.startswith("本") or day_token.startswith("这"):
                date = monday + timedelta(days=weekday - 1)
            else:
                date = today + timedelta(days=(weekday - 1 - today.weekday()) % 7)
                roll = "week"
    else:
        date = today
        if clock is not None and not period:
            roll = "day"

    if clock is not None:
        hour, minute = clock
        day_offset = 0
        effective_period = period or implicit_period
        if effective_period:
            if effective_period in ("凌晨", "清晨"):
                if hour == 12:
                    hour = 0
            elif effective_period in ("早上", "早晨", "上午"):
                pass
            elif effective_period == "中午":
                if 1 <= hour <= 5:
                    hour += 12
            elif effective_period in ("下午", "傍晚"):
                if 1 <= hour <= 11:
                    hour += 12
            elif effective_period in ("晚上", "晚间", "夜里", "夜晚"):
                if hour == 12:
                    day_offset = 1
                    hour = 0
                elif 1 <= hour <= 5:
                    day_offset = 1
                elif 6 <= hour <= 11:
                    hour += 12
            if not (0 <= hour <= 23):
                return None
        else:
            if hour == 24:
                day_offset = 1
                hour = 0
            elif 1 <= hour <= 6:
                # Bare "3点" usually means the afternoon; explicit periods already handled.
                hour += 12
                if hour > 23:
                    return None
            if not (0 <= hour <= 23):
                return None
        target = datetime(date.year, date.month, date.day, hour, minute, 0) + timedelta(days=day_offset)
    else:
        effective_period = period or implicit_period
        hour, minute = _PERIOD_DEADLINES.get(effective_period, (23, 59))
        target = datetime(date.year, date.month, date.day, hour, minute, 59)

    due = target.timestamp()
    if due <= now:
        if roll == "week":
            while due <= now:
                due += 7 * 86400.0
            return due
        if roll == "day":
            while due <= now:
                due += 86400.0
            return due
        return None
    return due


def parse_explicit_time(text, now=None):
    """Return an explicitly parsed due timestamp, or None when no time is stated.

    Args:
        text: Message or promise text.
        now: Reference timestamp (defaults to ``time.time()``).

    Returns:
        Local-timezone POSIX timestamp strictly greater than now, or None.
    """
    now = time.time() if now is None else float(now)
    due = _parse_explicit_at(str(text or ""), now)
    return due


# Alias kept for callers that prefer the shorter name.
parse_explicit = parse_explicit_time


def _due_with_fallback(text: str, now: float, default_hours: float):
    """Return ``(due:int, source:str)``; source is ``"parsed"`` or ``"default"``."""
    explicit = _parse_explicit_at(str(text or ""), now)
    if explicit is not None:
        return int(explicit), "parsed"
    hours = default_hours if isinstance(default_hours, (int, float)) and math.isfinite(default_hours) and default_hours > 0 else 24.0
    return int(now + hours * 3600), "default"


def parse_time(text, now=None, default_hours=24.0, templates=None) -> int:
    """Return the due timestamp for a promise sentence (with fallback).

    Args:
        text: Promise sentence.
        now: Reference timestamp (defaults to now).
        default_hours: Fallback when no explicit time can be parsed.
        templates: Optional loaded templates; its ``promise.default_hours`` is
            used when ``default_hours`` is not provided explicitly.

    Returns:
        POSIX timestamp (int) strictly after ``now``.
    """
    now = time.time() if now is None else float(now)
    hours = default_hours
    if templates is not None and hours == 24.0:
        hours = _default_hours(_spec(templates).get("promise") or {})
    due, _ = _due_with_fallback(str(text or ""), now, hours)
    return due


def parse_due(text, now=None, templates=None, default_hours=None) -> int:
    """Return the due timestamp using the relation template's default hours.

    This is the function :func:`observe` uses when recording a promise.
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    hours = _default_hours(spec.get("promise") or {}) if default_hours is None else default_hours
    due, _ = _due_with_fallback(str(text or ""), now, hours)
    return due


# ---------------------------------------------------------------------------
# State normalisation (legacy ``done`` boolean -> explicit status)
# ---------------------------------------------------------------------------

def _promise_status(item: dict) -> str:
    """Derive the authoritative status of a promise dict (legacy-safe)."""
    status = str(item.get("status") or "").strip().lower()
    if status in ("open", "done", "cancelled", "canceled", "broken"):
        if status == "canceled":
            status = STATUS_CANCELLED
        if status == STATUS_DONE and item.get("broken_at") and not item.get("done_at"):
            return STATUS_BROKEN
        return status
    if item.get("broken") or item.get("broken_at"):
        return STATUS_BROKEN
    if item.get("cancelled") or item.get("canceled"):
        return STATUS_CANCELLED
    if item.get("done"):
        # Old code only ever set done=True on broken promises (with broken_at)
        # or fulfilled ones; broken_at was handled above.
        return STATUS_DONE
    if item.get("broken_at"):
        return STATUS_BROKEN
    return STATUS_OPEN


def _normalize_state(data: dict) -> dict:
    """Normalise promises/sulk in place and return data."""
    raw = data.get("promises")
    if not isinstance(raw, list):
        raw = []
    raw_items = [item for item in raw if isinstance(item, dict)]
    existing_ids = {str(item.get("id")).strip() for item in raw_items
                    if isinstance(item.get("id"), str) and str(item.get("id")).strip()}
    used_ids = set()
    auto = 1
    clean = []
    for item in raw_items:
        status = _promise_status(item)
        item["status"] = status
        item["done"] = status != STATUS_OPEN  # legacy "closed" flag
        pid = str(item.get("id") or "").strip()
        if not pid or pid in used_ids:
            while True:
                candidate = "p%d" % auto
                auto += 1
                if candidate not in existing_ids and candidate not in used_ids:
                    pid = candidate
                    break
        item["id"] = pid
        used_ids.add(pid)
        clean.append(item)
    data["promises"] = clean
    if not isinstance(data.get("broken"), list):
        data["broken"] = []
    sulk = data.get("sulk")
    if not isinstance(sulk, dict):
        sulk = {"rounds": 0, "since": 0, "cause": ""}
    try:
        sulk["rounds"] = int(sulk.get("rounds") or 0)
    except (TypeError, ValueError):
        sulk["rounds"] = 0
    sulk.setdefault("since", 0)
    sulk.setdefault("cause", "")
    data["sulk"] = sulk
    return data


def _state(store: Store) -> dict:
    """Read relation state (normalised in memory, never written here).

    Args:
        store: State store.

    Returns:
        State dict with ``promises`` list, ``broken`` list and ``sulk`` mapping.
    """
    data = store.read("relation.json", {}) or {}
    if not isinstance(data, dict):
        data = {}
    return _normalize_state(data)


def _match(spec_part: dict, text: str) -> bool:
    """Report whether any configured keyword appears in the text.

    Args:
        spec_part: A spec section with a ``match`` list.
        text: Message text.

    Returns:
        True when something matched.
    """
    return any(str(word) and str(word) in text for word in (spec_part.get("match") or []))


# ---------------------------------------------------------------------------
# Promise cue recognition (flexible Chinese time wording; negation/past safe)
# ---------------------------------------------------------------------------

_FILLER_RE = re.compile(
    r"(?:到时候|一定|肯定|必须|准时|按时|记得|然后|我们|我|就|再|也|都|还|先|要|会|将|可以|能)"
)


def _norm_promise_text(text: str) -> str:
    """Normalise time/pronoun/filler words so template cues survive insertions.

    ``明天带你去`` becomes ``⏰带你去`` and therefore also matches
    ``明天晚上8点带你去``, ``今晚带你去``, ``后天一定带你去`` …
    """
    s = str(text or "")
    s = _DAY_RE.sub("⏰", s)
    s = _PERIOD_RE.sub("⏰", s)
    s = _COLON_RE.sub("⏰", s)
    s = _DIAN_RE.sub("⏰", s)
    s = re.sub(r"⏰+", "⏰", s)
    s = _FILLER_RE.sub("", s)
    s = re.sub(r"\s+", "", s)
    return s


_PROMISE_NEG_RE = re.compile(r"(?:不|没|没有|未|莫|勿|拒绝|休想|(?<![特分区类级性])别)")


def _negated_at(text: str, start: int) -> bool:
    """True when the 4 chars before ``start`` contain a negation cue."""
    return bool(_PROMISE_NEG_RE.search(text[max(0, start - 4):start]))


def _find_positive(haystack: str, needle: str) -> bool:
    """Find ``needle`` in ``haystack`` at least once without a negation before it."""
    if not needle:
        return False
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx < 0:
            return False
        if not _negated_at(haystack, idx):
            return True
        start = idx + 1


def _match_promise(part: dict, text: str) -> bool:
    """Match ``promise.match`` cues, tolerating inserted time/filler words.

    Direct substring matches are tried first (guarding against negated cues
    like "没答应你").  When a cue contains a time word, both cue and text are
    normalised so ``明天带你去`` also recognises ``明天晚上8点带你去`` / ``今晚带你去``.
    """
    body = str(text or "")
    if not body:
        return False
    words = [str(word) for word in (part.get("match") or []) if str(word)]
    for word in words:
        if _find_positive(body, word):
            return True
    norm_body = _norm_promise_text(body)
    for word in words:
        norm_word = _norm_promise_text(word)
        if norm_word and _find_positive(norm_body, norm_word):
            return True
    return False


_PAST_RE = re.compile(r"(?:昨天|前天|上次|刚才|刚刚|之前|以前|那天|早就|已经|已)")
_FUTURE_WORD_RE = re.compile(
    r"(?:明天|后天|大后天|明晚|明早|今晚|今夜|待会|等会|一会儿?|马上|回头|改天|下周|下个月|周末|下次|以后|将来|稍后|晚点|过几天|周五|周六|周日|周天)"
)


# ---------------------------------------------------------------------------
# Completion / cancellation recognition
# ---------------------------------------------------------------------------

_CLAUSE_SPLIT_RE = re.compile(r"[，,。；;！!？?\n\r]+")
_CLAUSE_JOIN_RE = re.compile(r"[，,。；;！!？?\n\r]+")

# Words stripped when working out the distinctive object of a promise
# (so "明天带你去吃面" -> "面" and "我吃完饭了" cannot be mistaken for it).
_STRIP_TIME_RE = re.compile(
    r"(?:大后天|后天|明天|明日|明晚|明早|今天|今日|今晚|今夜|今早|"
    r"这周末|这个周末|下周末|周末|下周|本周|这周|"
    r"(?:周|星期|礼拜)[一二三四五六日天]|"
    r"凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚间|夜里|夜晚|"
    r"下次|改天|回头|等会|待会|一会儿|马上|以后|将来|稍后|晚点|过几天|"
    r"\d{1,2}\s*[:：]\s*\d{1,2}|[0-9零〇一二两三四五六七八九十]{1,3}\s*[点时時](?:半|一刻|三刻|整|[0-9零〇一二两三四五六七八九十]{1,3}分?)?|"
    r"分钟|钟头|小时)"
)
_STRIP_TOKENS = sorted([
    "说好了", "说好", "约好了", "约好", "答应你", "答应", "保证", "一定", "肯定",
    "必须", "记得", "可以", "能不能", "好不好", "行不行", "好吗", "行吗",
    "我们", "你们", "她们", "他们", "咱们", "我", "你", "她", "他", "它", "咱",
    "带你去", "带我去", "带你", "带我", "陪你", "陪我", "一起去", "一起", "带", "陪",
    "去", "来", "给", "帮", "为", "做", "买", "看", "吃", "玩", "送", "请", "喝",
    "逛", "听", "唱", "学", "练", "准备", "收拾", "整理", "打扫", "订", "约", "取",
    "寄", "发", "还", "交", "弄", "搞", "办", "修", "洗", "写", "读", "画",
    "这件事", "那件事", "件事", "的事",
], key=len, reverse=True)
_MEASURE_RE = re.compile(r"[张个次份顿杯本支件条场家位只些点下幅段首篇封束盒瓶袋箱]")
_PARTICLES_RE = re.compile(r"[的了着过吧呀啊呢吗嘛哦喔啦喽咯哈嗯那这那个事]")


def _distinctive(text: str) -> str:
    """Extract the object-ish remainder of a promise for target matching."""
    s = str(text or "")
    s = _STRIP_TIME_RE.sub("", s)
    for token in _STRIP_TOKENS:
        s = s.replace(token, "")
    s = _MEASURE_RE.sub("", s)
    s = _PARTICLES_RE.sub("", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]", "", s)
    return s


def _distinctive_in(distinctive: str, text: str) -> bool:
    """True when every unique char of the distinctive object appears in text."""
    distinct = set(distinctive or "")
    return bool(distinct) and all(ch in text for ch in distinct)


# Tier A: generic completion of a task / promise (works without repeating object).
_DONE_GENERIC_RE = re.compile(
    r"(?:做到|完成|搞定|兑现|实现|解决|落实|办完|办好|办成|做完|做好|整完|整好|弄完|弄好|修完|修好)"
    r"(?:了|啦|喽|咯)"
)
_DONE_EXPLICIT_ALREADY_RE = re.compile(
    r"(?:已经|已|早就|终于|总算)\s*(?:经)?\s*"
    r"(?:完成|搞定|兑现|做到|实现|解决|落实|做完|做好|办完|办好|办成|整完|整好|弄完|弄好|修完|修好)"
)
_DONE_PHRASE_RE = re.compile(r"(?:没(?:有)?食言|兑现(?:了)?(?:承诺|诺言|约定)|完成了?(?:任务|目标))")

# Tier B: "已经 <action> … 了/过" (strong shared/past completion).
_DONE_ALREADY_ACTION_RE = re.compile(
    r"(?:已经|都已经|早就|终于|总算)[^，。！？；,.!?;]{0,14}"
    r"(?:去|来|吃|看|买|喝|玩|带|陪|给|请|送|取|订|约|学|练|画|写|收|拿|修|发|还|交|寄|读|听|唱|逛|做|办|弄|搞|收拾|整理|打扫)"
    r"[^，。！？；,.!?;]{0,8}(?:了|啦|喽|咯|过)"
)

# Tier C: action-specific perfectives — only trusted when the object also appears
# (or a shared "带你/陪你/我们一起" phrase makes clear what is being fulfilled).
_DONE_WEAK_RE = re.compile(
    r"(?:(?:[\u4e00-\u9fff]{1,2})(?:好|完|成|到|齐|妥)(?:了|啦|喽|咯)|"
    r"(?:去|来|吃|看|买|喝|玩|带|陪|给|请|送|取|订|约|学|练|画|写|收|拿|修|发|还|交|寄|读|听|唱|逛|做|办|弄|搞|收拾|整理|打扫)"
    r"(?:了|啦|喽|咯|过))"
)
_DONE_VERB_OBJ_RE = re.compile(
    r"(?:带|陪|请|吃|看|买|去|来|玩|做|画|写|喝|逛|送|取|订|约|学|练|准备|收拾|整理|打扫)"
    r"[^，。！？；,.!?;\s]{1,4}(?:了|啦|喽|咯)"
)
_NOT_DONE_AGREEMENT_RE = re.compile(r"^(?:说好|约好|讲好|谈好|聊好|商量好|约定好|答应好|想好|打算好)")
_SHARED_ACTION_RE = re.compile(r"(?:带你|陪你|带我去|陪我去|我们|咱们|一起去|带我|陪我)")

_NEG_PREFIX_RE = re.compile(
    r"(?:没|没有|未|还没|还没能|没能|无法|不能|不会|来不及|忘了|忘记|不打算|没打算|不要|不用)"
)
_INTENT_RE = re.compile(r"(?:打算|准备|计划|想要|想|会|要|将|一定|保证|答应|说好|争取|尽量|记得|必须)")
_SOLID_PAST_RE = re.compile(r"(?:已经|已|早就|终于|总算|刚刚|刚才)")
_FUTURE_TIME_RE = re.compile(
    r"(?:明天|后天|大后天|明晚|明早|待会|等会|一会儿?|马上|回头|改天|下周|下个月|周末|下次|以后|将来|稍后|晚点|过几天)"
)


def _cue_allowed(clause: str, start: int, end: int) -> bool:
    """Reject negated / future-intent / agreement-only completion cues."""
    if _NEG_PREFIX_RE.search(clause[max(0, start - 5):start]):
        return False
    matched = clause[start:end]
    if _NOT_DONE_AGREEMENT_RE.match(matched):
        return False
    # Agreement words like "说好了" matched by the broad weak pattern.
    for agreement in ("说好", "约好", "讲好", "谈好", "聊好", "商量好", "想好"):
        if matched.startswith(agreement):
            return False
    prefix_to_cue = clause[:end]
    futures = list(_FUTURE_TIME_RE.finditer(prefix_to_cue))
    if futures:
        last_future_end = futures[-1].end()
        if not _SOLID_PAST_RE.search(prefix_to_cue[last_future_end:]):
            return False
    if not _SOLID_PAST_RE.search(clause[max(0, start - 6):end]):
        if _INTENT_RE.search(clause[max(0, start - 4):start]):
            return False
    return True


def _any_allowed(pattern, clause: str) -> bool:
    for match in pattern.finditer(clause):
        if _cue_allowed(clause, match.start(), match.end()):
            return True
    return False


def _custom_done_match(promise_spec: dict, clause: str) -> bool:
    for word in promise_spec.get("done_match") or []:
        word = str(word or "")
        if not word:
            continue
        start = 0
        while True:
            idx = clause.find(word, start)
            if idx < 0:
                break
            if _cue_allowed(clause, idx, idx + len(word)):
                return True
            start = idx + 1
    return False


def _done_tier(clause: str, promise_spec: dict) -> str:
    """Return ``""`` / ``"generic"`` / ``"already"`` / ``"action"``."""
    if _custom_done_match(promise_spec, clause):
        return "generic"
    if _any_allowed(_DONE_GENERIC_RE, clause) or _any_allowed(_DONE_PHRASE_RE, clause):
        return "generic"
    if _any_allowed(_DONE_EXPLICIT_ALREADY_RE, clause):
        return "generic"
    if _any_allowed(_DONE_ALREADY_ACTION_RE, clause):
        return "already"
    if _any_allowed(_DONE_WEAK_RE, clause) or _any_allowed(_DONE_VERB_OBJ_RE, clause):
        return "action"
    return ""


def _done_cue_present(clause: str, promise_spec: dict) -> bool:
    return bool(_done_tier(clause, promise_spec))


_CANCEL_RE = re.compile(
    r"(?:取消|作废|撤销|撤回|不算数|不算了|当我没说(?:过)?|别当真|免了|"
    r"(?:先|暂时|今天|明天|后天|今晚|这次)?不(?:去|来|陪|带|做|买|看|约|吃|玩|学|练|画|写)了|"
    r"去不了|来不了|陪不了|带不了|做不了|买不了|看不了|吃不了|玩不了|"
    r"去不成了|来不成了|带不成了|陪不成了|做不成了|"
    r"不用(?:你)?(?:带|陪|去|来|做|买|看|准备|送|接)|"
    r"别(?:去|来|陪|带|做|买|看|约|吃|玩)了|"
    r"不想(?:去|来|陪|带|做|买|看|约|吃|玩)了|"
    r"没空(?:去|来|陪|带|玩))"
)
_CANCEL_SHORT_RE = re.compile(r"^(?:算了|不用了|不必了|罢了)[吧啦了。.!！~～\s]*$")
_CANCEL_SUANLE_RE = re.compile(r"算了[^，。！？；,.!?;]{0,8}(?:不|别|取消|免|作废|算了)")


def _cancel_guarded(text: str, word: str) -> bool:
    """True when ``word`` occurs in text without "别取消/不要取消" style negation."""
    if not word:
        return False
    start = 0
    while True:
        idx = text.find(word, start)
        if idx < 0:
            return False
        before = text[max(0, idx - 3):idx]
        if not re.search(r"(?:别|不要|不用|不能|不许|不准)$", before):
            return True
        start = idx + 1


def _cancel_cue(clause: str, promise_spec: dict) -> bool:
    stripped = clause.strip()
    if _CANCEL_SHORT_RE.match(stripped):
        return True
    if _CANCEL_SUANLE_RE.search(stripped):
        return True
    for match in _CANCEL_RE.finditer(stripped):
        before = stripped[max(0, match.start() - 3):match.start()]
        if re.search(r"(?:别|不要|不用|不能|不许|不准)$", before):
            continue
        return True
    for word in promise_spec.get("cancel_match") or []:
        if _cancel_guarded(stripped, str(word or "")):
            return True
    return False


# ---------------------------------------------------------------------------
# Target scoring / selection
# ---------------------------------------------------------------------------

def _bigrams(text: str) -> set:
    text = str(text or "")
    return {text[i:i + 2] for i in range(max(0, len(text) - 1))}


def _target_score(item: dict, text: str) -> float:
    ptext = str(item.get("text") or "")
    if not ptext:
        return 0.0
    score = 2.0 * len(_bigrams(ptext) & _bigrams(text))
    distinctive = _distinctive(ptext)
    if distinctive:
        score += sum(1.0 for ch in set(distinctive) if ch in text)
    return score


def _pick_item(items: list[dict], text: str):
    """Pick the promise most similar to ``text``; latest on ties."""
    if not items:
        return None
    best = None
    best_key = None
    for index, item in enumerate(items):
        try:
            created = float(item.get("created") or 0)
        except (TypeError, ValueError):
            created = 0.0
        key = (_target_score(item, text), created, index)
        if best_key is None or key > best_key:
            best_key = key
            best = item
    return best


def _done_target(clause: str, items: list[dict], tier: str):
    """Choose which open promise a completion clause refers to, or None."""
    if not items:
        return None
    if tier == "generic":
        return _pick_item(items, clause)
    # Action-specific tiers: require the promise's object to be mentioned.
    candidates = []
    for item in items:
        distinctive = _distinctive(str(item.get("text") or ""))
        if distinctive and _distinctive_in(distinctive, clause):
            candidates.append(item)
    if candidates:
        # Prefer the candidate with the highest lexical similarity (tie -> latest).
        return _pick_item(candidates, clause)
    if _SHARED_ACTION_RE.search(clause):
        # "带你去过了" / "我们去成了" without repeating the object: best/latest.
        return _pick_item(items, clause)
    if tier == "already" and len(items) == 1:
        # "已经买好了" with exactly one open promise — clearly about that one.
        return items[0]
    return None


def _close_item(item: dict, status: str, now: float) -> None:
    """Close one promise dict in place (status/done/resolved timestamps)."""
    item["status"] = status
    item["done"] = True
    item["resolved_at"] = int(now)
    if status == STATUS_DONE:
        item["done_at"] = int(now)
    elif status == STATUS_CANCELLED:
        item["cancelled_at"] = int(now)
    elif status == STATUS_BROKEN:
        item["broken_at"] = int(now)


def _new_result() -> dict:
    return {
        "promise": "", "promise_id": "", "id": "", "due": 0, "due_source": "",
        "made_up": False, "done": [], "cancelled": [], "done_ids": [],
        "cancelled_ids": [], "resolved": [],
    }


def _record_resolution(out: dict, item: dict, status: str) -> None:
    text = str(item.get("text") or "")
    pid = str(item.get("id") or "")
    if status == STATUS_DONE:
        out["done"].append(text)
        out["done_ids"].append(pid)
    elif status == STATUS_CANCELLED:
        out["cancelled"].append(text)
        out["cancelled_ids"].append(pid)
    out["resolved"].append({"id": pid, "text": text, "status": status})


def _open_items(data: dict) -> list[dict]:
    return [item for item in data["promises"] if _promise_status(item) == STATUS_OPEN]


def _find_promise(data: dict, target=None, open_only: bool = True):
    """Find one promise by id / exact or partial text / index / latest."""
    promises = [item for item in data["promises"]
                if not open_only or _promise_status(item) == STATUS_OPEN]
    if not promises:
        return None
    if target is None:
        # Latest by created (append order breaks ties).
        return _pick_item(promises, "")
    if isinstance(target, dict):
        target = target.get("id") or target.get("text") or ""
    if isinstance(target, bool):
        return None
    if isinstance(target, int):
        # Prefer index into the full promise list when it points at an open one;
        # otherwise fall back to index into the open list.
        try:
            candidate = data["promises"][target]
        except IndexError:
            candidate = None
        if isinstance(candidate, dict) and (not open_only or _promise_status(candidate) == STATUS_OPEN):
            return candidate
        try:
            candidate = promises[target]
        except IndexError:
            return None
        return candidate if isinstance(candidate, dict) else None
    text = str(target or "").strip()
    if not text:
        return None
    for item in promises:
        if str(item.get("id") or "") == text:
            return item
    for item in promises:
        if str(item.get("text") or "") == text:
            return item
    hits = [item for item in promises if text in str(item.get("text") or "")]
    if hits:
        return _pick_item(hits, text)
    return None


def resolve_promise(store: Store, target=None, status: str = STATUS_DONE, now=None) -> dict | None:
    """Explicitly close one open promise as done or cancelled.

    Args:
        store: State store.
        target: Promise id, exact/partial text, index (int), or None for the
            latest open promise.
        status: ``"done"`` or ``"cancelled"``.
        now: Current timestamp.

    Returns:
        The closed promise dict (a copy), or None when no matching open promise
        exists.  Already closed promises are never re-closed or flipped.
    """
    if status not in (STATUS_DONE, STATUS_CANCELLED):
        raise ValueError("status must be 'done' or 'cancelled'")
    now = time.time() if now is None else float(now)
    data = _state(store)
    item = _find_promise(data, target, open_only=True)
    if item is None:
        return None
    _close_item(item, status, now)
    store.write("relation.json", data)
    return dict(item)


def mark_done(store: Store, target=None, now=None) -> dict | None:
    """Host API: mark the matching open promise done (see :func:`resolve_promise`)."""
    return resolve_promise(store, target, STATUS_DONE, now=now)


def mark_cancelled(store: Store, target=None, now=None) -> dict | None:
    """Host API: mark the matching open promise cancelled (not a broken promise)."""
    return resolve_promise(store, target, STATUS_CANCELLED, now=now)


mark_canceled = mark_cancelled  # US spelling alias
complete_promise = mark_done
fulfill_promise = mark_done
cancel_promise = mark_cancelled


def get_promise(store: Store, target):
    """Return one promise dict (open or closed) by id/text/index, or None."""
    return _find_promise(_state(store), target, open_only=False)


# ---------------------------------------------------------------------------
# Owner-message observation
# ---------------------------------------------------------------------------

def _promise_clauses(body: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_SPLIT_RE.split(body) if part.strip()]


def _record_new_promise(data: dict, promise_spec: dict, body: str, clause: str,
                        now: float, out: dict) -> bool:
    """Try to record a new promise from one clause; return True when recorded."""
    if not _match_promise(promise_spec, clause):
        # A cue phrase may have been split by punctuation; fall back to the body.
        if not (len(_promise_clauses(body)) == 1 and _match_promise(promise_spec, body)):
            return False
    if _cancel_cue(clause, promise_spec) or _done_cue_present(clause, promise_spec):
        return False
    # Past-tense statements ("昨天答应你…") are not new promises.
    if _PAST_RE.search(clause) and not _FUTURE_WORD_RE.search(clause):
        return False
    try:
        max_open = int(promise_spec.get("max_open") or 8)
    except (TypeError, ValueError):
        max_open = 8
    if len(_open_items(data)) >= max_open:
        return False
    hours = _default_hours(promise_spec)
    due, source = _due_with_fallback(clause, now, hours)
    if source == "default":
        # Time may sit in another clause ("明天，带你去吃面").
        alt_due, alt_source = _due_with_fallback(body, now, hours)
        if alt_source == "parsed":
            due, source = alt_due, alt_source
    item = {
        "id": "p" + uuid.uuid4().hex[:10],
        "text": body[:60],
        "created": int(now),
        "due": int(due),
        "status": STATUS_OPEN,
        "done": False,
        "due_source": source,
    }
    data["promises"].append(item)
    out["promise"] = item["text"]
    out["promise_id"] = item["id"]
    out["id"] = item["id"]
    out["due"] = item["due"]
    out["due_source"] = source
    return True


def observe(store: Store, text, now=None, templates=None) -> dict:
    """Update promises / sulk from one owner message.

    Processing order per clause:
      1. cancellation ("算了不去了"/"取消…") -> matching open promise cancelled;
      2. clear completion ("我做到了"/"已经带你去吃面了"/"她做好了"…)
         -> matching open promise done;
      3. new promise cue from the template -> recorded with parsed due time.
    A clause can never both close an old promise and create a new one, so
    ordinary text or a fresh promise is not mistaken for fulfilment.

    Args:
        store: State store.
        text: Owner message.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        Dict with ``promise`` (text when a new promise was recorded), ``id`` /
        ``promise_id``, ``due``, ``due_source``, ``made_up`` (True when an
        apology cleared the sulk), ``done`` / ``cancelled`` (lists of promise
        texts closed by this message), ``done_ids`` / ``cancelled_ids`` and
        ``resolved`` (``{"id","text","status"}`` entries).
    """
    body = str(text or "").strip()
    out = _new_result()
    if not body:
        return out
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    data = _state(store)
    promise_spec = spec.get("promise") or {}

    new_promise_recorded = False
    # Only promises that were open *before* this message can be closed by it;
    # a new promise recorded in one clause must never be fulfilled by another
    # clause of the same message ("明天带你去吃面，做好了叫你").
    initial_open = list(_open_items(data))
    for clause in _promise_clauses(body):
        open_items = [item for item in initial_open if _promise_status(item) == STATUS_OPEN]
        if open_items and _cancel_cue(clause, promise_spec):
            item = _pick_item(open_items, clause)
            if item is not None:
                _close_item(item, STATUS_CANCELLED, now)
                _record_resolution(out, item, STATUS_CANCELLED)
            continue
        if open_items:
            tier = _done_tier(clause, promise_spec)
            if tier:
                item = _done_target(clause, open_items, tier)
                if item is not None:
                    _close_item(item, STATUS_DONE, now)
                    _record_resolution(out, item, STATUS_DONE)
                    continue
        if not new_promise_recorded:
            if _record_new_promise(data, promise_spec, body, clause, now, out):
                new_promise_recorded = True

    makeup = spec.get("makeup") or {}
    if data["sulk"].get("rounds") and _match(makeup, body):
        data["sulk"] = {"rounds": 0, "since": int(now), "cause": ""}
        out["made_up"] = True

    store.write("relation.json", data)
    return out


def note_owner_message(store: Store, now=None, templates=None) -> str:
    """Count one sulk round; clear it after ``sulk.max_rounds``.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        ``"sulk"`` when still sulking, ``"over"`` when it just ended, else "".
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    sulk_spec = spec.get("sulk") or {}
    data = _state(store)
    sulk = data["sulk"]
    rounds = int(sulk.get("rounds") or 0)
    if rounds <= 0:
        return ""
    rounds += 1
    limit = max(1, int(sulk_spec.get("max_rounds") or 2))
    if rounds > limit:  # 允许冷 limit 轮，再多就必须下台阶
        data["sulk"] = {"rounds": 0, "since": int(now), "cause": ""}
        store.write("relation.json", data)
        return "over"
    sulk["rounds"] = rounds
    sulk["max_rounds"] = limit
    data["sulk"] = sulk
    store.write("relation.json", data)
    return "sulk"


def check_broken(store: Store, now=None, templates=None) -> list[str]:
    """Turn overdue open promises into broken ones and apply the template cost.

    ``broken.mood_delta`` / ``broken.emotion`` are applied once per call that
    breaks at least one promise; every newly broken promise gets
    ``status="broken"`` + ``broken_at``, and an active sulk is (re)started with
    round 1 using ``sulk.max_rounds``.  Closed promises (done/cancelled/broken)
    are never touched again.

    Args:
        store: State store.
        now: Current timestamp.
        templates: Loaded templates.

    Returns:
        List of broken promise texts.
    """
    now = time.time() if now is None else float(now)
    spec = _spec(templates)
    broken_spec = spec.get("broken") or {}
    data = _state(store)
    broke: list[str] = []
    for item in data["promises"]:
        if _promise_status(item) != STATUS_OPEN:
            continue
        try:
            due = float(item.get("due") or 0)
        except (TypeError, ValueError):
            due = 0.0
        if due and now >= due:
            _close_item(item, STATUS_BROKEN, now)
            broke.append(str(item.get("text") or ""))
    if not broke:
        return []
    data["broken"] = (data["broken"] + [{"ts": int(now), "text": text} for text in broke])[-20:]
    try:
        delta = float(broken_spec.get("mood_delta") or 0.0)
    except (TypeError, ValueError):
        delta = 0.0
    if delta:
        mood = store.read("mood.json", {}) or {}
        configured_baseline = float(mood_config(templates)["baseline"])
        try:
            value = float(mood.get("value"))
        except (TypeError, ValueError):
            value = configured_baseline
        try:
            baseline = float(mood.get("baseline")) if mood.get("baseline") is not None else configured_baseline
        except (TypeError, ValueError):
            baseline = configured_baseline
        value = max(0.0, min(1.0, value + delta))
        store.write("mood.json", {"value": round(value, 4), "baseline": baseline, "ts": int(now)})
    effects = broken_spec.get("emotion") or {}
    if effects:
        emotion.bump(store, effects, now=now, templates=templates, cause="失约")
    sulk_spec = spec.get("sulk") or {}
    data["sulk"] = {
        "rounds": 1,
        "since": int(now),
        "cause": broke[0][:40],
        "max_rounds": max(1, int(sulk_spec.get("max_rounds") or 2)),
    }
    store.write("relation.json", data)
    return broke


def sulk_active(store: Store) -> bool:
    """Report whether a sulk is running.

    Args:
        store: State store.

    Returns:
        True when ``sulk.rounds`` is positive.
    """
    return int(_state(store)["sulk"].get("rounds") or 0) > 0


def open_promises(store: Store, now=None) -> list[dict]:
    """List promises that are still open (not done/cancelled/broken).

    Args:
        store: State store.
        now: Kept for API compatibility (expiry is applied by
            :func:`check_broken`, not by reading).

    Returns:
        List of open promise dicts.
    """
    return _open_items(_state(store))
