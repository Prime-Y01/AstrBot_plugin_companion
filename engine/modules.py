# -*- coding: utf-8 -*-
"""Module switches and their defaults — one table, one source of truth.

Every switch is ``<name>_enabled`` in the plugin config. Anything that must stay
off unless the user explicitly turns it on belongs in ``DEFAULTS`` with ``False``;
the rest default to ``True``. Doing this in one place is what stops the classic
"missing key silently enables a private feature" bug.
"""

from __future__ import annotations

DEFAULTS = {
    "emotion": True,
    "body": True,
    "relation": True,
    "hobbies": True,
    "growth": True,
    "panel": True,
    "state_inject": True,
    "intimacy": False,  # 私密模块：必须显式开启，缺键一律关
}


def resolve(config) -> dict:
    """Build the module switch mapping from the plugin config.

    Args:
        config: Raw plugin config dict (may be empty or partial).

    Returns:
        Mapping of module name to bool, using :data:`DEFAULTS` for missing keys.
    """
    cfg = config if isinstance(config, dict) else {}
    return {
        name: bool(cfg.get(f"{name}_enabled", default))
        for name, default in DEFAULTS.items()
    }
