# -*- coding: utf-8 -*-
"""主动消息判定（通用版）：挑一个由头，**只判定、不发送**。

AstrBot 插件在 ``engine/proactive_service.py`` 里调用本模块：真正去写一句话、
经 ``context.send_message`` 发送的是那个宿主服务，不是这里。下面的库接口
依然只写判定状态，可单独使用、可测试。

四类由头按优先级依次看，回调由宿主注入，模块不 import 任何业务代码：

1. ``loops_provider``     没做完 / 没说完的事；
2. ``reminders_provider`` 答应过、到点的事；
3. ``ambient_provider``   此刻能感知的具体事实（天气、时间……）；
4. ``thread_provider``    今天做过的事。

回调签名 ``provider(now) -> 候选``；候选可以是：

- 一个 dict：``{"text": "要发的意思", "reason": "为什么现在找", "reason_type": "..."}``，
  ``text`` 必填，``reason`` 用于 24 小时去重（缺省取 text 前 40 字），
  ``reason_type`` 缺省取回调所属类别；
- 上述 dict 的 list（按顺序挑第一个没用过的）；
- 一个字符串（当作 text）；
- ``None`` / 空列表（这一类现在没有由头）。

限频：滚动 24 小时内最多 ``daily_cap`` 条（默认 1，设 0 即全停）；
同一个 ``reason`` 24 小时内不重复；``quiet`` 安静时段内一律不判。
``evaluate()`` 命中后只返回 ``{"reason_type", "reason", "text"}`` 并记一条
**pending**，不占额度；宿主真正发出后必须调 ``mark_sent(now)`` 才把这条
计入 24h 限频并扣额度。没调 ``mark_sent`` 就不扣，但同一个由头在 pending
有效期内不会重复返回。只会写 ``<data_dir>/proactive/state.json``；
发不发、怎么发由宿主决定。
构造时省略 ``store`` 会用包自己的 ``data/``（本地 demo 够用）；接进 bot 时
请传 ``Store(plugin_data)``，别写宿主的 ``data/``。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import clock as time
from .store import Store, safe_rel

DEFAULT_DAILY_CAP = 1
DEFAULT_QUIET = (23.5, 8.0)
SENT_WINDOW = 24 * 3600
KEEP_SENT = 50

_PACKAGE_DATA = Path(__file__).resolve().parent.parent / "data"
_SPACES = re.compile(r"\s+")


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


def _reason_hash(reason):
    """Short stable hash of a reason (used for 24h de-duplication).

    Args:
        reason: One-line anchor description.

    Returns:
        Hex digest prefix.
    """
    return hashlib.sha1(str(reason or "").strip().encode("utf-8")).hexdigest()[:16]


def _hour_float(now):
    """Local time of day as a float hour.

    Args:
        now: Epoch seconds.

    Returns:
        Hour with minutes as a fraction, e.g. 23.5 for 23:30.
    """
    lt = time.localtime(now)
    return lt.tm_hour + lt.tm_min / 60.0


def _quiet_window(value):
    """Normalize a quiet-window setting.

    Args:
        value: ``None`` (off), ``[start, end]`` / ``(start, end)`` in float
            hours, or ``{"start": .., "end": ..}``.

    Returns:
        ``(start, end)`` tuple, or None when the window is off / invalid.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        value = [value.get("start"), value.get("end")]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        return (float(value[0]), float(value[1]))
    except (TypeError, ValueError):
        return None


def _in_quiet(hour, window):
    """Whether a float hour falls inside the quiet window.

    Args:
        hour: Local hour with fraction.
        window: Result of :func:`_quiet_window`, or None.

    Returns:
        True when nothing may be picked.
    """
    if window is None:
        return False
    start, end = window
    if start == end:
        return False
    if start > end:
        return hour >= start or hour < end
    return start <= hour < end


def _candidates(provider, now):
    """Call one provider and flatten its answer into candidate dicts.

    A broken provider only removes its own category; it never raises into the
    host's heartbeat.

    Args:
        provider: Callable ``(now) -> candidate(s)``, or None.
        now: Epoch seconds handed to the provider.

    Returns:
        List of candidate dicts (possibly empty).
    """
    if not callable(provider):
        return []
    try:
        raw = provider(now)
    except Exception:  # noqa: BLE001 - a bad provider must not break the beat
        return []
    if raw is None or raw is False:
        return []
    if isinstance(raw, str):
        return [{"text": raw}]
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, (list, tuple)):
        rows = []
        for item in raw:
            if isinstance(item, str):
                rows.append({"text": item})
            elif isinstance(item, dict):
                rows.append(item)
        return rows
    return []


class Proactive:
    """Decide whether there is something worth saying right now.

    The host owns the data directory; the only file written is
    ``proactive/state.json`` under it (plus an optional ``proactive/config.json``
    the host may edit at runtime).
    """

    def __init__(
        self,
        store=None,
        loops_provider=None,
        reminders_provider=None,
        ambient_provider=None,
        thread_provider=None,
        daily_cap=DEFAULT_DAILY_CAP,
        quiet=DEFAULT_QUIET,
        enabled=True,
        min_score=0.0,
        same_topic_hours=24,
        state_path="proactive/state.json",
        config_path="proactive/config.json",
    ):
        """Bind the decider to a data directory and four optional providers.

        Args:
            store: ``Store`` instance, a directory path, or None (package
                data dir).
            loops_provider: Callable for unfinished things.
            reminders_provider: Callable for due promises / reminders.
            ambient_provider: Callable for something concrete right now.
            thread_provider: Callable for something done today.
            daily_cap: Rolling 24h cap; 0 stops it entirely.
            quiet: Quiet window in float hours, or None to disable.
            enabled: Master switch. ``False`` is a hard off: no runtime
                config file can turn it back on.
            min_score: Skip candidates whose ``score`` is below this (0 = off).
            same_topic_hours: Skip a candidate whose ``topic`` was used within
                this many hours (0 = off).
            state_path: Relative state file under the data directory.
            config_path: Optional runtime config under the data directory.

        Raises:
            ValueError: When a path is absolute or escapes the store.
        """
        self.store = _as_store(store)
        self.providers = (
            ("loops", loops_provider),
            ("reminders", reminders_provider),
            ("ambient", ambient_provider),
            ("thread", thread_provider),
        )
        self.daily_cap = daily_cap
        self.quiet = quiet
        self.min_score = min_score
        self.same_topic_hours = same_topic_hours
        self.enabled = bool(enabled)
        self._hard_off = not self.enabled
        self.state_path = safe_rel(state_path, "proactive/state.json")
        self.config_path = safe_rel(config_path, "proactive/config.json")
        self.last_blocked = ""

    @classmethod
    def from_templates(cls, templates, **kwargs):
        """Build a decider from ``templates/persona/proactive.json``.

        Args:
            templates: Result of :func:`engine.template.load`.
            **kwargs: Extra constructor arguments (providers, store, ...).

        Returns:
            :class:`Proactive` instance with the template's limits applied.
        """
        spec = {}
        if isinstance(templates, dict):
            spec = templates.get("proactive") or {}
        def _hour(value, fallback):
            try:
                text = str(value)
                hour, minute = text.split(":")
                return int(hour) + int(minute) / 60.0
            except (TypeError, ValueError):
                return fallback

        raw_quiet = spec.get("quiet_hours", DEFAULT_QUIET)
        if isinstance(raw_quiet, (list, tuple)) and not raw_quiet:
            quiet_window = None  # [] 显式关闭安静时段，而不是回落到默认窗口
        else:
            quiet = DEFAULT_QUIET if raw_quiet is None else raw_quiet
            try:
                quiet_window = (_hour(quiet[0], DEFAULT_QUIET[0]), _hour(quiet[1], DEFAULT_QUIET[1]))
            except (TypeError, IndexError, KeyError):
                quiet_window = DEFAULT_QUIET
        try:
            daily_cap = max(0, int(spec.get("daily_cap", DEFAULT_DAILY_CAP)))
        except (TypeError, ValueError):
            daily_cap = DEFAULT_DAILY_CAP
        kwargs.setdefault("enabled", bool(spec.get("enabled", False)))
        kwargs.setdefault("daily_cap", daily_cap)
        kwargs.setdefault("quiet", quiet_window)
        kwargs.setdefault("min_score", spec.get("min_score") or 0.0)
        kwargs.setdefault("same_topic_hours", spec.get("same_topic_hours") or 0)
        return cls(**kwargs)

    def _config(self):
        """Merge construction defaults with the optional runtime config file.

        Returns:
            Dict with enabled (bool), daily_cap (int), quiet (window or None).
        """
        try:
            cap = max(0, int(self.daily_cap))
        except (TypeError, ValueError):
            cap = DEFAULT_DAILY_CAP
        try:
            min_score = max(0.0, float(self.min_score or 0.0))
        except (TypeError, ValueError):
            min_score = 0.0
        try:
            topic_hours = max(0.0, float(self.same_topic_hours or 0.0))
        except (TypeError, ValueError):
            topic_hours = 0.0
        cfg = {
            "enabled": bool(self.enabled),
            "daily_cap": cap,
            "quiet": _quiet_window(self.quiet),
            "min_score": min_score,
            "same_topic_hours": topic_hours,
        }
        if self._hard_off:
            # 构造参数 enabled=False 是硬关：配置文件也不能打开。
            return cfg
        raw = self.store.read(self.config_path, {}) if self.config_path else {}
        if not isinstance(raw, dict):
            return cfg
        if "enabled" in raw:
            cfg["enabled"] = bool(raw.get("enabled"))
        if "daily_cap" in raw:
            try:
                cfg["daily_cap"] = max(0, int(raw.get("daily_cap")))
            except (TypeError, ValueError):
                pass
        if "quiet" in raw:
            cfg["quiet"] = _quiet_window(raw.get("quiet"))
        return cfg

    def _load_state(self):
        """Read the module state (recent decisions + last send time).

        Returns:
            State dict; empty when the file is missing or broken.
        """
        data = self.store.read(self.state_path, {})
        return data if isinstance(data, dict) else {}

    def _save_state(self, state, now):
        """Persist the module state.

        Args:
            state: Full state to write.
            now: Current timestamp (stored as ``updated``).
        """
        state["updated"] = int(now)
        self.store.write(self.state_path, state)

    @staticmethod
    def _recent_sent(state, now):
        """Decisions inside the rolling 24-hour window.

        Args:
            state: State dict.
            now: Current timestamp.

        Returns:
            List of send records newer than ``SENT_WINDOW``.
        """
        rows = []
        for row in state.get("sent") or []:
            if not isinstance(row, dict):
                continue
            try:
                at = float(row.get("at") or 0)
            except (TypeError, ValueError):
                continue
            if at and now - at < SENT_WINDOW:
                rows.append(row)
        return rows

    @staticmethod
    def _recent_pending(state, now):
        """Decided-but-not-yet-sent anchors inside the 24-hour window.

        Pending rows only de-duplicate anchors; they never spend the daily
        quota. They expire on the same rolling window as sends.

        Args:
            state: State dict.
            now: Current timestamp.

        Returns:
            List of pending records newer than ``SENT_WINDOW``.
        """
        rows = []
        for row in state.get("pending") or []:
            if not isinstance(row, dict):
                continue
            try:
                at = float(row.get("at") or 0)
            except (TypeError, ValueError):
                continue
            if at and now - at < SENT_WINDOW:
                rows.append(row)
        return rows

    def _block(self, reason):
        """Remember why nothing was picked and return None.

        Args:
            reason: ``disabled`` / ``quiet`` / ``daily_cap`` / ``no_anchor``.

        Returns:
            None, so callers can ``return self._block(...)``.
        """
        self.last_blocked = reason
        return None

    def evaluate(self, now=None):
        """Pick at most one anchor, honouring the hard limits.

        Order is fixed: switch -> quiet hours -> rolling 24h cap -> providers
        in priority order -> same-reason 24h de-duplication. A successful pick
        is recorded as **pending** in ``proactive/state.json``; nothing is sent
        and no quota is spent until the host calls :meth:`mark_sent`.

        Args:
            now: Epoch seconds; defaults to the active clock.

        Returns:
            ``{"reason_type", "reason", "text"}`` when something was picked,
            otherwise None. ``self.last_blocked`` says why (for logs/tests).
        """
        stamp = time.time() if now is None else float(now)
        cfg = self._config()
        self.last_blocked = ""
        if not cfg["enabled"]:
            return self._block("disabled")
        if _in_quiet(_hour_float(stamp), cfg["quiet"]):
            return self._block("quiet")

        state = self._load_state()
        sent = self._recent_sent(state, stamp)
        if len(sent) >= cfg["daily_cap"]:
            return self._block("daily_cap")
        pending = self._recent_pending(state, stamp)
        used = {str(row.get("hash") or "") for row in sent}
        used.update(str(row.get("hash") or "") for row in pending)
        topics = set()
        if cfg["same_topic_hours"] > 0:
            window = cfg["same_topic_hours"] * 3600
            for row in list(sent) + list(pending):
                topic = str(row.get("topic") or "").strip()
                try:
                    at = float(row.get("at") or 0)
                except (TypeError, ValueError):
                    at = 0.0
                if topic and stamp - at < window:
                    topics.add(topic)

        for name, provider in self.providers:
            for candidate in _candidates(provider, stamp):
                text = _clean(candidate.get("text"))
                if not text:
                    continue
                reason = _clean(candidate.get("reason"), 120) or text[:40]
                reason_type = str(candidate.get("reason_type") or name).strip() or name
                digest = _reason_hash(reason)
                if digest in used:
                    continue
                if cfg["min_score"] > 0 and candidate.get("score") is not None:
                    try:
                        if float(candidate.get("score")) < cfg["min_score"]:
                            continue
                    except (TypeError, ValueError):
                        pass
                topic = str(candidate.get("topic") or "").strip()
                if topic and topic in topics:
                    continue
                pending.append(
                    {
                        "at": int(stamp),
                        "hash": digest,
                        "reason_type": reason_type,
                        "reason": reason,
                        "topic": topic,
                    }
                )
                state["pending"] = pending[-KEEP_SENT:]
                if sent:
                    state["sent"] = sent[-KEEP_SENT:]
                state["last_decided"] = int(stamp)
                self._save_state(state, stamp)
                return {
                    "reason_type": reason_type,
                    "reason": reason,
                    "text": text,
                }
        return self._block("no_anchor")

    def mark_sent(self, now=None):
        """Commit the latest pending pick after the host really sent it.

        Only this call spends the rolling 24h quota and locks the anchor for
        24 hours. Calling it without a pending pick is a no-op.

        Args:
            now: Epoch seconds of the actual send; defaults to the active
                clock.

        Returns:
            True when a pending pick was committed; False when there was none.
        """
        stamp = time.time() if now is None else float(now)
        state = self._load_state()
        pending = self._recent_pending(state, stamp)
        if not pending:
            if state.get("pending"):
                state["pending"] = []
                self._save_state(state, stamp)
            return False
        row = max(pending, key=lambda item: float(item.get("at") or 0))
        sent = self._recent_sent(state, stamp)
        sent.append(
            {
                "at": int(stamp),
                "hash": str(row.get("hash") or ""),
                "reason_type": str(row.get("reason_type") or ""),
                "reason": str(row.get("reason") or ""),
                "topic": str(row.get("topic") or ""),
                "decided_at": int(row.get("at") or 0),
            }
        )
        state["sent"] = sent[-KEEP_SENT:]
        state["pending"] = [item for item in pending if item is not row][-KEEP_SENT:]
        state["last_sent"] = int(stamp)
        self._save_state(state, stamp)
        return True
