#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 snapshot / restore / A/B compare for the portable sandbox.

Snapshots live under ``sandbox/snapshots/<name>/data``. They contain only the
sandbox's own example world; no host ``data/`` is read.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SNAPSHOT_DIR = HERE / "snapshots"
TZ = timezone.utc
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


def safe_name(name: str) -> str:
    text = str(name or "").strip()
    if not _NAME_RE.match(text):
        raise ValueError("snapshot 名字只能用字母/数字/._-，1..40 字")
    return text


def snapshot_path(name: str) -> Path:
    return SNAPSHOT_DIR / safe_name(name)


def save(data_dir, name: str, meta: dict | None = None, force: bool = False) -> dict:
    """Copy a sandbox data dir into ``snapshots/<name>``."""
    name = safe_name(name)
    target = snapshot_path(name)
    if target.exists():
        if not force:
            raise FileExistsError("快照已存在：%s（加 --force 覆盖）" % name)
        shutil.rmtree(target)
    target.mkdir(parents=True)
    shutil.copytree(Path(data_dir), target / "data")
    payload = {
        "name": name,
        "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "meta": dict(meta or {}),
    }
    (target / "meta.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"name": name, "path": str(target), "meta": payload}


def load(name: str) -> tuple[Path, dict]:
    """Return ``(snapshot_dir, meta)``; raises FileNotFoundError."""
    target = snapshot_path(name)
    data = target / "data"
    if not data.is_dir():
        raise FileNotFoundError("快照不存在：%s" % name)
    try:
        meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    return target, meta


def list_all() -> list[dict]:
    rows = []
    if not SNAPSHOT_DIR.exists():
        return rows
    for target in sorted(SNAPSHOT_DIR.iterdir()):
        if not target.is_dir() or not (target / "data").is_dir():
            continue
        try:
            meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        rows.append({"name": target.name, "path": str(target), "meta": meta})
    return rows


def _emotion_delta(a: dict, b: dict) -> dict:
    names = sorted(set(a or {}) | set(b or {}))
    return {
        name: {
            "a": round(float((a or {}).get(name) or 0.0), 3),
            "b": round(float((b or {}).get(name) or 0.0), 3),
            "delta": round(float((b or {}).get(name) or 0.0) - float((a or {}).get(name) or 0.0), 3),
        }
        for name in names
    }


def compare_reports(a: dict, b: dict) -> dict:
    """Stable, side-by-side diff of two sandbox reports."""
    scalars = (
        "days", "activity_before", "activity_after", "transitions",
        "mood_before", "mood_after", "memory_before", "memory_after",
        "timeline_before", "timeline_after",
    )
    diff = {}
    for key in scalars:
        if a.get(key) != b.get(key):
            diff[key] = {"a": a.get(key), "b": b.get(key)}
    before_delta = _emotion_delta(a.get("emotion_before"), b.get("emotion_before"))
    after_delta = _emotion_delta(a.get("emotion_after"), b.get("emotion_after"))
    before_delta = {name: row for name, row in before_delta.items() if row["delta"] != 0}
    after_delta = {name: row for name, row in after_delta.items() if row["delta"] != 0}
    if before_delta:
        diff["emotion_before"] = before_delta
    if after_delta:
        diff["emotion_after"] = after_delta
    va = [row.get("verdict") for row in (a.get("dialogue") or [])]
    vb = [row.get("verdict") for row in (b.get("dialogue") or [])]
    if va != vb:
        diff["dialogue_verdicts"] = {"a": va, "b": vb}
    oa = (a.get("observations") or {}).get("after") or {}
    ob = (b.get("observations") or {}).get("after") or {}
    if oa != ob:
        diff["observations_after"] = {"a": oa, "b": ob}
    return {
        "same": not diff,
        "a": {"run_id": a.get("run_id"), "data_dir": a.get("data_dir"), "errors": a.get("errors", [])},
        "b": {"run_id": b.get("run_id"), "data_dir": b.get("data_dir"), "errors": b.get("errors", [])},
        "diff": diff,
        "prod_data_unchanged": bool(a.get("prod_data_unchanged")) and bool(b.get("prod_data_unchanged")),
    }
