#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""沙箱假时钟：有 ``DSH_NOW`` 时走假时间，否则透传标准库。

这是生产 ``scripts/clock.py`` 的移植版；本包已经把同一份移植放在
``engine/clock.py``，这里只做一层沙箱朝向的门面，让 ``sandbox/run.py``
可以 ``from sandbox import clock``，不再依赖宿主的 ``scripts/``。

- ``DSH_NOW`` 支持 Unix 时间戳（秒）或 ISO 8601（``2026-11-09T15:00:00+08:00``、
  ``...Z``）；没有设置时完全透传标准库 ``time``。
- ``strftime`` 兼容三种入参：不传（当前时钟）、epoch 秒、``struct_time``。
- ``set_now`` / ``advance`` / ``clear`` 给沙箱运行器用；``sleep`` 在假时钟下
  直接跳过，测试不会真等。

用法::

    from sandbox import clock
    clock.set_now("2026-11-09T15:00:00+08:00")
    clock.time()                 # 假时间
    clock.strftime("%m-%d %H:%M")  # 同一个时钟
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.clock import (  # noqa: E402,F401
    advance,
    asctime,
    clear,
    ctime,
    gmtime,
    is_fake,
    localtime,
    mktime,
    monotonic,
    now,
    perf_counter,
    set_now,
    sleep,
    strftime,
    strptime,
    time,
    time_ns,
)

__all__ = [
    "advance",
    "asctime",
    "clear",
    "ctime",
    "gmtime",
    "is_fake",
    "localtime",
    "mktime",
    "monotonic",
    "now",
    "perf_counter",
    "set_now",
    "sleep",
    "strftime",
    "strptime",
    "time",
    "time_ns",
]


def __getattr__(name: str):
    """把 ``engine.clock`` 的其余标准库透传属性也代理过来。"""
    from engine import clock as _clock

    return getattr(_clock, name)
