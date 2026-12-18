# -*- coding: utf-8 -*-
"""Persist dated, character-owned milestones in the panel's growth database."""
from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from datetime import datetime

from .store import Store


def persona_name(store, templates=None):
    templates = templates or {}
    profile = (store.read("panel_profile.json", {}) or {}).get("profile") or {}
    return str(templates.get("_persona_name") or profile.get("her_name")
               or (templates.get("example") or {}).get("name") or "TA")[:40]


def record(store, *, identity, text, persona, ts, source, kind):
    key = source + "_" + hashlib.sha256((persona + "\0" + identity).encode()).hexdigest()
    path = store.path("growth/growth.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        # Keep schema migration, the duplicate check and insertion under one writer lock.
        con.execute("begin immediate")
        con.execute("create table if not exists milestones (id integer primary key autoincrement, "
                    "ts integer, text text, key text, kind text, source text, created integer, status text)")
        columns = {row[1] for row in con.execute("pragma table_info(milestones)")}
        for field in ("persona", "date"):
            if field not in columns:
                con.execute(f"alter table milestones add column {field} text")
        if con.execute("select 1 from milestones where key=?", (key,)).fetchone():
            con.commit()
            return None
        day = datetime.fromtimestamp(ts).date().isoformat()
        con.execute("insert into milestones(ts,text,key,kind,source,created,status,persona,date) "
                    "values(?,?,?,?,?,?,'active',?,?)", (int(ts), text[:160], key, kind, source,
                                                        int(time.time()), persona, day))
        con.commit()
        return key
    finally:
        con.close()


# Owner input. Accept a single affirmative clause naming the character or both
# participants, with an explicit completed action. Ambiguous prose is skipped.
_TIME = r"(?:今天|昨天|刚刚|刚才|终于|已经|这次)*"
_OBJECT = r"[\w《》·]{1,50}"
_RESULT = (rf"(?:(?:完成|做完|画完|看完|读完|写完|学会|做好|画好|写好|收到|做出)了?{_OBJECT}"
           rf"|(?:煮|画|看|做|读|写)了{_OBJECT}"
           rf"|把{_OBJECT}(?:做完|画完|看完|读完|写完|做好|画好|写好)了)")
_UNCERTAIN = re.compile(r"[?？吗么吧“”‘’\"'：:]|是不是|有没有|难道|如果|要是|希望|但愿|想要|计划|打算|梦想|愿望|明天|将来|可能|也许|听说|据说|假设|假如|没|不曾|还未|谁|能否|是否|不知道|差点|差一点")


def maybe_add_first(store: Store, text_value, now=None, templates=None):
    text = (text_value or "").strip()
    if "第一次" not in text or len(text) > 160 or _UNCERTAIN.search(text):
        return None
    persona = persona_name(store, templates)
    actor = rf"(?:你|我们|{re.escape(persona)})"
    subject = rf"(?:{actor}{_TIME}第一次(?:独立|自己|一起)?|(?:我{_TIME})?第一次(?:和你|跟你)一起)"
    match = re.fullmatch(_TIME + subject + rf"(?P<event>{_RESULT})"
                         + r"(?:[，,](?:我很开心|真开心|太棒了|好棒))?[。！!]?", text)
    if not match:
        return None
    return record(store, identity=match['event'], text=text, persona=persona,
                  ts=time.time() if now is None else now, source="chat", kind="first")
