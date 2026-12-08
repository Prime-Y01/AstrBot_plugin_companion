"""时钟封装：有 ``DSH_NOW`` 时用假时间，否则完全透传标准库。

用法::

    import clock as time
    time.time()          # DSH_NOW 优先
    time.strftime(...)   # 按同一时钟

``DSH_NOW`` 支持 Unix 时间戳（秒）或 ISO 8601（例如
``2026-11-09T15:00:00+08:00``）。测试/沙箱只需要设置环境变量，不 monkeypatch
标准库；没有 ``DSH_NOW`` 时仍调用标准库 ``time``，所以现有测试对
``time.time`` 的临时替换仍然生效。
"""

from __future__ import annotations

import os
import time as _time
from datetime import datetime

_RAW_KEYS = ("DSH_NOW",)


def _parse(value: str) -> float:
    """Parse a Unix timestamp or ISO 8601 string into an epoch float."""
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).timestamp()


def _raw() -> str:
    for key in _RAW_KEYS:
        value = os.environ.get(key)
        if value:
            return value
    return ""


def is_fake() -> bool:
    """Whether ``DSH_NOW`` is currently set."""
    return bool(_raw())


def now() -> float:
    """Current epoch seconds; fake clock wins when configured."""
    raw = _raw()
    if raw:
        return _parse(raw)
    return _time.time()


def time() -> float:
    """Alias for :func:`now` (mirrors ``time.time``)."""
    return now()


def time_ns() -> int:
    """Nanoseconds since the epoch on the active clock."""
    return int(now() * 1_000_000_000)


def localtime(seconds: float | None = None):
    """``time.localtime`` on the active clock."""
    return _time.localtime(now() if seconds is None else seconds)


def gmtime(seconds: float | None = None):
    """``time.gmtime`` on the active clock."""
    return _time.gmtime(now() if seconds is None else seconds)


def strftime(format: str, seconds=None) -> str:
    """``time.strftime`` on the active clock.

    ``seconds`` may also be an existing ``struct_time`` (callers often pass
    ``time.localtime(ts)``); in that case it is used as-is.
    """
    if seconds is None:
        stamp = localtime()
    elif isinstance(seconds, _time.struct_time):
        stamp = seconds
    else:
        stamp = localtime(seconds)
    return _time.strftime(format, stamp)


def strptime(value: str, format: str):
    """Pass through to ``time.strptime``."""
    return _time.strptime(value, format)


def mktime(value) -> float:
    """Pass through to ``time.mktime``."""
    return _time.mktime(value)


def asctime(value=None) -> str:
    """``time.asctime`` with the active clock as the default."""
    return _time.asctime(localtime() if value is None else value)


def ctime(seconds: float | None = None) -> str:
    """``time.ctime`` on the active clock."""
    return _time.ctime(now() if seconds is None else seconds)


def sleep(seconds: float) -> None:
    """Skip sleeping when a fake clock is active (tests stay fast)."""
    if not is_fake():
        _time.sleep(seconds)


def monotonic() -> float:
    """Real monotonic clock; elapsed-time logic should not be faked."""
    return _time.monotonic()


def perf_counter() -> float:
    """Real performance counter."""
    return _time.perf_counter()


def set_now(value: str | float) -> None:
    """Set ``DSH_NOW`` for subsequent calls (mostly for sandbox runners)."""
    os.environ["DSH_NOW"] = str(value)


def advance(seconds: float) -> float:
    """Advance the fake clock and return the new epoch."""
    value = now() + float(seconds)
    set_now(value)
    return value


def clear() -> None:
    """Remove ``DSH_NOW`` and return to the real clock."""
    os.environ.pop("DSH_NOW", None)


def __getattr__(name: str):
    """Delegate any other stdlib time attribute."""
    return getattr(_time, name)
