# -*- coding: utf-8 -*-
"""今日主线（通用版）：把「今天发生过什么」收成一条线。

状态只写宿主给的 data 目录下的 ``today_thread.json``::

    {"day": "2026-11-10",
     "items": [{"at": 1794286000, "kind": "event",
                "text": "做了饭", "src": "demo"}]}

约定：

- 同一段 text 24 小时内只留一条；
- 最多 40 条，超出丢最旧的；
- 跨天自动清空（文件里只有当天）；
- 跨零点补记旧事（00:05 记 23:55 的事）不清空当天，条目落在当天这条线上。

模块不认人、不读聊天记录、不调 LLM：调用方传进来的就是一句普通的话。
构造时省略 ``store`` 会用包自己的 ``data/``（本地 demo 够用）；接进 bot 时
请传 ``Store(plugin_data)``，别写宿主的 ``data/``。
"""

from __future__ import annotations

import re
from pathlib import Path

from . import clock as time
from .store import Store, safe_rel

MAX_ITEMS = 40
DEDUPE_SECONDS = 24 * 3600
LINE_ITEMS = 6
LINE_TEXT_MAX = 26

_PACKAGE_DATA = Path(__file__).resolve().parent.parent / "data"
_SPACES = re.compile(r"\s+")
_TRIM = " ，。！？；,.!?;、…~～"
_KEY_DROP = re.compile(r"[\s，。！？、,.!?~…—\-]+")


def _as_store(target=None):
    """Accept a Store or a directory path; default to the package data dir.

    Args:
        target: ``Store`` instance, a directory path, or None.

    Returns:
        A ``Store`` rooted at the given directory (``<package>/data`` by
        default).
    """
    if target is None:
        return Store(_PACKAGE_DATA)
    if hasattr(target, "read") and hasattr(target, "write") and hasattr(target, "path"):
        return target
    return Store(target)


def _clean(value, limit=200):
    """Collapse whitespace and truncate one line of text.

    Args:
        value: Raw text.
        limit: Maximum characters kept.

    Returns:
        Clean string, possibly empty.
    """
    return _SPACES.sub(" ", str(value or "")).strip()[:limit]


def _day(stamp):
    """Calendar day of an epoch timestamp on the active clock.

    Args:
        stamp: Epoch seconds.

    Returns:
        ``YYYY-MM-DD`` string.
    """
    return time.strftime("%Y-%m-%d", time.localtime(stamp))


def _at_of(item):
    """Timestamp of a stored item, tolerant of broken values.

    Args:
        item: Stored item dict.

    Returns:
        Epoch seconds, or 0.0 when missing/invalid.
    """
    try:
        return float(item.get("at") or 0)
    except (TypeError, ValueError):
        return 0.0


class TodayThread:
    """One thread of today's small things.

    The host decides where the state lives; pass the plugin data directory
    (or an existing ``Store``). Nothing is written outside it.
    """

    def __init__(self, store=None, path="today_thread.json"):
        """Bind the thread to a data directory.

        Args:
            store: ``Store`` instance, a directory path, or None (package
                data dir).
            path: Relative file name under that data directory.

        Raises:
            ValueError: When ``path`` is absolute or escapes the store.
        """
        self.store = _as_store(store)
        self.path = safe_rel(path, "today_thread.json")

    def _load(self):
        """Read the state file; a missing or broken file reads as empty.

        Returns:
            Dict with ``day`` (str) and ``items`` (list of dicts).
        """
        data = self.store.read(self.path, {})
        if not isinstance(data, dict):
            return {"day": "", "items": []}
        items = [x for x in (data.get("items") or []) if isinstance(x, dict)]
        return {"day": str(data.get("day") or ""), "items": items}

    def _save(self, day, items):
        """Persist at most ``MAX_ITEMS`` items for one day.

        Args:
            day: Calendar day string.
            items: Items already sorted oldest first.
        """
        self.store.write(self.path, {"day": str(day), "items": list(items)[-MAX_ITEMS:]})

    def reset_if_new_day(self, now=None):
        """Clear the thread when the calendar day changed.

        Args:
            now: Epoch seconds; defaults to the active clock.

        Returns:
            True when an old day was cleared and the day switched.
        """
        stamp = time.time() if now is None else float(now)
        day = _day(stamp)
        if self._load()["day"] == day:
            return False
        self._save(day, [])
        return True

    def add(self, kind, text, src="", at=None):
        """Append one line to today's thread.

        Args:
            kind: Free-form label, e.g. ``event`` / ``talk`` / ``thought`` /
                ``plan`` (anything is accepted; ``event`` is the fallback).
            text: What happened, in one short sentence.
            src: Where it came from, e.g. ``diary`` / ``chat`` / ``demo``.
            at: Epoch seconds; defaults to the active clock. A timestamp from
                an earlier day is treated as backfill: it never clears today.

        Returns:
            True when appended; False when the text is empty or the same text
            was already recorded within 24 hours.
        """
        body = _clean(text)
        if not body:
            return False
        stamp = time.time() if at is None else float(at)
        today = _day(time.time())
        data = self._load()
        if _day(stamp) == today:
            # 正常路径：用「现在」判日，而不是条目时间。
            self.reset_if_new_day()
            data = self._load()
            day = data["day"] or today
        else:
            # 跨零点补记：条目时间不属于今天，不能拿它判日（那会把今天
            # 清空、把 day 退回昨天）。今天已有的照旧保留；文件还停在
            # 旧一天时从今天重新起线，补记也落在今天这条线上，免得
            # 刚写的那条在下一次读时被跨天清空。
            if data["day"] != today:
                data = {"day": today, "items": []}
            day = today
        items = data["items"]
        for item in items:
            if _clean(item.get("text")) == body and abs(stamp - _at_of(item)) < DEDUPE_SECONDS:
                return False
        items.append(
            {
                "at": int(stamp),
                "kind": _clean(kind, 20) or "event",
                "text": body,
                "src": _clean(src, 40),
            }
        )
        items.sort(key=_at_of)
        self._save(day, items)
        return True

    def recent(self, n=5, now=None):
        """Latest items, newest first.

        Args:
            n: How many items to return.
            now: Epoch seconds for the day check; defaults to the active clock.

        Returns:
            List of independent item dicts (at/kind/text/src), newest first.
        """
        try:
            want = int(n)
        except (TypeError, ValueError):
            want = 5
        if want <= 0:
            return []
        self.reset_if_new_day(now)
        items = sorted(self._load()["items"], key=_at_of, reverse=True)
        return [dict(item) for item in items[:want]]

    def today_line(self, now=None):
        """One-line summary of today, oldest first.

        Args:
            now: Epoch seconds for the day check; defaults to the active clock.

        Returns:
            A line like ``今天：做了饭、看了一集动画``; empty when nothing has
            been recorded yet.
        """
        self.reset_if_new_day(now)
        rows = sorted(self._load()["items"], key=_at_of)[-LINE_ITEMS:]
        parts = []
        seen = set()
        for item in rows:
            text = _clean(item.get("text")).strip(_TRIM)
            if not text:
                continue
            text = text[:LINE_TEXT_MAX]
            key = _KEY_DROP.sub("", text)
            if key in seen:
                continue
            seen.add(key)
            parts.append(text)
        if not parts:
            return ""
        return "今天：" + "、".join(parts)
