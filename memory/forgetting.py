"""Emotion-weighted forgetting for memory episodes."""

from __future__ import annotations

import math

NEUTRAL_HALF_LIFE_DAYS = 45.0
EMOTION_BOOST = 0.9
MAX_EMOTION = 2.0


def half_life_days(emotion: float) -> float:
    """Return a half-life that grows with emotional intensity.

    Args:
        emotion: Signed intensity in roughly -2..2.

    Returns:
        Half-life in days.
    """
    intensity = min(MAX_EMOTION, abs(float(emotion or 0)))
    return NEUTRAL_HALF_LIFE_DAYS * (1.0 + EMOTION_BOOST * intensity)


def strength(importance: float, emotion: float, age_days: float) -> float:
    """Return the current strength of a memory.

    Args:
        importance: Initial importance (0-1).
        emotion: Signed emotional intensity.
        age_days: Age in days.

    Returns:
        Strength between 0 and 1.
    """
    if age_days <= 0:
        return max(0.0, min(1.0, float(importance or 0)))
    decay = math.pow(0.5, age_days / half_life_days(emotion))
    return max(0.0, min(1.0, float(importance or 0) * decay))
