#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic portable reaction text (a stand-in, not an LLM).

The sandbox cannot call a model. This module turns the current portable state
into one short reply so a timeline can assert ``expect_reply`` tokens. It is
deliberately small and predictable; production wording is out of scope.
"""
from __future__ import annotations

try:
    from engine.store import Store
except ImportError:
    from store import Store  # type: ignore
try:
    from . import profile as sandbox_profile
except ImportError:
    import profile as sandbox_profile  # type: ignore


def respond(store: Store, text: str, ts: float) -> dict:
    """Return ``{"text": ..., "reason": ...}`` for one owner line."""
    state = sandbox_profile.read_state(store)
    mood = float(state.get("mood") or 0.62)
    health = str(state.get("health") or "healthy")
    weather = str(state.get("weather") or "")
    place = str(state.get("place") or state.get("location") or "")
    wallet = state.get("wallet")
    body = str(text or "")
    reason = "neutral"

    if health in ("sick", "ill", "injured"):
        reason = "health"
        line = "先躺会儿，别硬撑；我在这儿，慢慢来。"
    elif any(word in body for word in ("对不起", "抱歉", "我错了")):
        reason = "apology"
        line = "我还在缓，但你愿意说，我就听。"
    elif any(word in body for word in ("累", "难受", "头疼", "不舒服")):
        reason = "tired"
        line = "先坐下歇一会儿，别把累都自己扛着。"
    elif any(word in body for word in ("回来", "到家")):
        reason = "back"
        line = "回来了就好，先喝口水。"
    elif "雨" in weather:
        reason = "rain"
        line = "外面在下雨，慢一点，别淋着。"
    elif isinstance(wallet, (int, float)) and float(wallet) < 10:
        reason = "wallet"
        line = "钱不多了，今天先不买别的，够用就好。"
    elif mood < 0.3:
        reason = "low_mood"
        line = "嗯，我在；不想说话也可以，先靠一会儿。"
    elif place in ("outside", "out", "外面", "商场"):
        reason = "outside"
        line = "在外面别走太快，我等你回来。"
    else:
        line = "嗯，我听着呢。"
    return {"text": line, "reason": reason}
