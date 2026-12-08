# -*- coding: utf-8 -*-
"""Lightweight file store for the plugin data directory."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath


def safe_rel(value, default):
    """Normalize a path that must stay inside a :class:`Store`.

    Only relative paths under the store are accepted; absolute paths (POSIX,
    Windows drive letters, UNC) and ``..`` components raise instead of
    silently escaping the data directory.

    Args:
        value: Caller-supplied path; empty / None falls back to ``default``.
        default: Fallback relative path.

    Returns:
        Normalized relative path using ``/`` separators.

    Raises:
        ValueError: When the path is absolute or contains a ``..`` component.
    """
    raw = str(value or "").strip()
    if not raw:
        raw = str(default or "").strip()
    parts = [part for part in re.split(r"[\\/]+", raw) if part and part != "."]
    if any(part == ".." for part in parts):
        raise ValueError("path must stay inside the store: %r" % raw)
    windows = PureWindowsPath(raw)
    if windows.is_absolute() or windows.drive or windows.root:
        raise ValueError("path must be relative to the store: %r" % raw)
    if PurePosixPath(raw).is_absolute() or not parts:
        raise ValueError("path must be a file inside the store: %r" % raw)
    return "/".join(parts)


class Store:
    def __init__(self, data_dir):
        self.data = Path(data_dir).resolve()
        self.data.mkdir(parents=True, exist_ok=True)

    def path(self, rel):
        return self.data / rel

    def exists(self, rel):
        return self.path(rel).exists()

    def read(self, rel, default=None):
        try:
            with self.path(rel).open("r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except FileNotFoundError:
            return default
        except Exception:
            return default

    def write(self, rel, data):
        path = self.path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(str(tmp), str(path))

    def write_if_missing(self, rel, data):
        if not self.exists(rel):
            self.write(rel, data)

    def append_jsonl(self, rel, row):
        path = self.path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
