"""User-supplied local files -> editable persona templates (no network)."""
from __future__ import annotations

import copy
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from datetime import date as _date, datetime, timezone
from zoneinfo import ZoneInfo


def _clean(value) -> str:
    return str(value or "").strip()


def _ical_text(value: str) -> str:
    return value.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def _unfold(text: str) -> list[str]:
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith((" ", "\t")) and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _ical_dt(value: str, params: dict):
    """Return (datetime, is_date_only). Bad/unsupported values return (None, False)."""
    raw = _clean(value)
    if re.fullmatch(r"\d{8}", raw):
        return None, True  # all-day dates are handled by the caller
    try:
        if raw.endswith("Z"):
            return datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(), False
        if raw.endswith("z"):
            return datetime.strptime(raw.upper(), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(), False
        if "T" in raw:
            dt = datetime.strptime(raw, "%Y%m%dT%H%M%S")
        else:
            dt = datetime.strptime(raw, "%Y%m%dT%H%MG")  # never reached for normal input
        tzid = params.get("TZID")
        if tzid:
            dt = dt.replace(tzinfo=ZoneInfo(tzid)).astimezone()
        return dt, False
    except Exception:
        return None, False


def _parse_ics_events(text: str):
    events, warnings = [], []
    current = None
    for line in _unfold(text):
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            current = {"params": {}, "rrule": False, "all_day": False}
        elif upper == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            head, value = line.split(":", 1)
            parts = head.split(";")
            key = parts[0].upper()
            params = {}
            for part in parts[1:]:
                if "=" in part:
                    k, v = part.split("=", 1)
                    params[k.upper()] = v
            if key in ("DTSTART", "DTEND"):
                raw = _clean(value)
                if re.fullmatch(r"\d{8}", raw):
                    current["all_day"] = True
                    current[key] = None
                else:
                    current[key], _ = _ical_dt(raw, params)
            elif key in ("SUMMARY", "LOCATION", "DESCRIPTION"):
                current[key] = _ical_text(value)
            elif key == "RRULE":
                current["rrule"] = True
    return events, warnings


def import_calendar(body: dict, text: str, date: str | None = None) -> dict:
    """Import timed VEVENTs of one local day into a full-day cyclic schedule."""
    if not isinstance(text, str) or "BEGIN:VEVENT" not in text.upper():
        raise ValueError("没有找到日历事件（需要标准 ICS 文件）。")
    events, warnings = _parse_ics_events(text)
    timed = []
    skipped_rrule = skipped_allday = 0
    for ev in events:
        start, end = ev.get("DTSTART"), ev.get("DTEND")
        if ev.get("all_day") or not isinstance(start, datetime) or not isinstance(end, datetime):
            skipped_allday += 1
            continue
        if end <= start:
            warnings.append("结束时间不晚于开始时间的事件已跳过")
            continue
        if ev.get("rrule"):
            skipped_rrule += 1
            continue
        timed.append(ev)
    available = sorted({ev["DTSTART"].date().isoformat() for ev in timed})
    if date is None:
        if not available:
            raise ValueError("没有可导入的带起止时间事件（全天/重复事件不会自动展开）。")
        date = available[0]
    try:
        chosen = _date.fromisoformat(date)
    except ValueError:
        raise ValueError("日期格式应为 YYYY-MM-DD。") from None
    if chosen.isoformat() not in available:
        offered = "、".join(available[:8]) or "无"
        raise ValueError(f"日历里在 {date} 没有带起止时间的事件。可选日期：{offered}")
    day_events, skipped_cross = [], 0
    for ev in timed:
        start, end = ev["DTSTART"], ev["DTEND"]
        if start.date() != chosen:
            continue
        if end.date() != chosen:
            skipped_cross += 1
            continue
        first = start.hour * 60 + start.minute + (1 if start.second else 0)
        last = end.hour * 60 + end.minute + (1 if end.second else 0)
        if last <= first or first >= 1440:
            continue
        day_events.append((max(0, first), min(1440, last), ev.get("SUMMARY") or "日历事件", ev.get("LOCATION") or "未填写地点"))
    day_events.sort(key=lambda row: (row[0], row[1]))
    items, cursor = [], 0

    def idle(start: int):
        hh, mm = divmod(start, 60)
        items.append({"start": f"{hh:02d}:{mm:02d}", "id": "idle", "label": "未安排", "location": "未安排",
                      "map_place": "", "away": False, "energy_per_hour": 0, "energy_on_enter": 0})

    skipped_overlap = 0
    for first, last, label, location in day_events:
        if first < cursor:
            skipped_overlap += 1
            continue
        if first > cursor:
            idle(cursor)
        hh, mm = divmod(first, 60)
        items.append({"start": f"{hh:02d}:{mm:02d}", "id": f"calendar_{len(items) + 1}", "label": label[:160],
                      "location": location[:100], "map_place": "", "away": False,
                      "energy_per_hour": 0, "energy_on_enter": 0})
        cursor = last
    if cursor < 1440:
        idle(cursor)
    if not items:
        raise ValueError("所选日期没有可用事件。")
    for label, count in (("重复规则 RRULE（仅导入首次事件以外无法自动展开）", skipped_rrule), ("全天事件", skipped_allday),
                         ("跨日事件", skipped_cross), ("重叠事件", skipped_overlap)):
        if count:
            warnings.append(f"{label}跳过 {count} 条")
    out = copy.deepcopy(body)
    out.setdefault("schedule", {})["items"] = items
    out["schedule"]["enabled"] = True
    other_dates = [d for d in available if d != date]
    if other_dates:
        warnings.append(f"只导入了 {date}；该日历另有日期 {len(other_dates)} 天未导入")
    return {"body": out, "summary": f"已从 {len(day_events) - skipped_overlap} 个日历事件生成 {len(items)} 段日程序列（{date}），空档已补「未安排」。",
            "warnings": warnings, "date": date, "events": len(day_events) - skipped_overlap}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first_text(node, *names):
    for child in node:
        if _local_name(child.tag) in names and _clean(child.text):
            return _clean(child.text)
    return ""


def _coords(lat, lon, name):
    try:
        la = float(str(lat).strip()) if _clean(lat) else None
        lo = float(str(lon).strip()) if _clean(lon) else None
    except (TypeError, ValueError):
        return None, None, True
    if la is None or lo is None:
        return None, None, bool(la is None) != bool(lo is None)
    if not (-90 <= la <= 90 and -180 <= lo <= 180):
        return None, None, True
    return la, lo, False


def _place(name, address="", district="", lat=None, lon=None):
    la, lo, bad = _coords(lat, lon, name)
    return {"name": _clean(name)[:120], "address": _clean(address)[:300], "district": _clean(district)[:80],
            "latitude": la, "longitude": lo}, bad


def _parse_xml_places(root, fmt):
    rows = []
    for node in root.iter():
        kind = _local_name(node.tag)
        if fmt == "gpx" and kind == "wpt":
            rows.append(_place(_first_text(node, "name"), _first_text(node, "desc", "cmt"), _first_text(node, "type"),
                               node.attrib.get("lat"), node.attrib.get("lon")))
        elif fmt == "kml" and kind == "Placemark":
            pt = next((c for c in node.iter() if _local_name(c.tag) == "Point"), None)
            if pt is None:
                continue
            coords = next((c for c in pt.iter() if _local_name(c.tag) == "coordinates"), None)
            if coords is None or not _clean(coords.text):
                continue
            nums = _clean(coords.text).split()[-1].split(",")
            lon = nums[0] if len(nums) > 1 else None
            lat = nums[1] if len(nums) > 1 else None
            desc = _first_text(node, "description")
            rows.append(_place(_first_text(node, "name"), desc, "", lat, lon))
    return rows


def _parse_geo_places(data):
    feats = data.get("features", []) if isinstance(data, dict) else data if isinstance(data, list) else []
    rows = []
    for feat in feats if isinstance(feats, list) else []:
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry") if isinstance(feat.get("geometry"), dict) else feat
        if str(geom.get("type") or "").lower() != "point":
            continue
        coords = geom.get("coordinates")
        if not isinstance(coords, (list, tuple)) or len(coords) < 2:
            continue
        props = feat.get("properties") if isinstance(feat.get("properties"), dict) else feat
        rows.append(_place(props.get("name") or props.get("title") or props.get("名称"),
                           props.get("address") or props.get("地址"), props.get("district") or props.get("区域") or props.get("区县"),
                           coords[1], coords[0]))
    return rows


def _parse_csv_places(text):
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    alias = {
        "name": ("name", "title", "名称", "名字", "地点", "地点名"), "address": ("address", "addr", "地址", "描述", "description"),
        "district": ("district", "area", "区域", "区县", "行政区", "城市"), "latitude": ("latitude", "lat", "纬度", "y"),
        "longitude": ("longitude", "lon", "lng", "经度", "x"),
    }
    def pick(row, key):
        for candidate in alias[key]:
            for header, value in row.items():
                if _clean(header).lower() == candidate.lower() or _clean(header) == candidate:
                    return value
        return ""
    rows = []
    for row in reader:
        if not any(_clean(v) for v in row.values() if isinstance(v, str)):
            continue
        rows.append(_place(pick(row, "name"), pick(row, "address"), pick(row, "district"), pick(row, "latitude"), pick(row, "longitude")))
    return rows


def import_places(body: dict, text: str, format: str | None = None) -> dict:
    """Parse point places from GPX/KML/GeoJSON/CSV and merge into body.world.places."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("地点文件是空的。")
    text = text.lstrip("\ufeff")
    fmt = _clean(format).lower().lstrip(".")
    if not fmt:
        probe = text.lstrip()
        low = probe[:5000].lower()
        if low.startswith(("<?xml", "<gpx")) and "<gpx" in low:
            fmt = "gpx"
        elif "<kml" in low or "<placemark" in low:
            fmt = "kml"
        elif probe.startswith(("{", "[")):
            fmt = "geojson"
        else:
            fmt = "csv"
    warnings = []
    try:
        if fmt in ("gpx", "kml"):
            root = ET.fromstring(text)
            rows = _parse_xml_places(root, fmt)
        elif fmt in ("geojson", "json"):
            rows = _parse_geo_places(json.loads(text))
        elif fmt == "csv":
            rows = _parse_csv_places(text)
        else:
            raise ValueError("只支持 GPX、KML、GeoJSON、CSV 地点文件。")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"{fmt.upper()} 文件解析失败：{exc}") from None
    cleaned, bad_coord, unnamed = [], 0, 0
    for row, bad in rows:
        if not row["name"]:
            unnamed += 1
            continue
        if bad:
            bad_coord += 1
            row["latitude"] = row["longitude"] = None
        cleaned.append(row)
    if not cleaned:
        raise ValueError("文件里没有可导入的带名称地点（仅支持点地标）。")
    out = copy.deepcopy(body)
    world = out.setdefault("world", {})
    existing = world.get("places") if isinstance(world.get("places"), list) else []
    def key(p):
        la, lo = p.get("latitude"), p.get("longitude")
        try:
            la, lo = (round(float(la), 6) if la is not None else None), (round(float(lo), 6) if lo is not None else None)
        except (TypeError, ValueError):
            la = lo = None
        return (_clean(p.get("name")).casefold(), la, lo)
    seen = {key(p) for p in existing if isinstance(p, dict)}
    added = 0
    merged = list(existing)
    for row in cleaned:
        k = key(row)
        if k in seen:
            continue
        seen.add(k); merged.append(row); added += 1
    world["places"] = merged
    if bad_coord:
        warnings.append(f"{bad_coord} 个地点坐标缺失/格式不对，已置为 null")
    if unnamed:
        warnings.append(f"{unnamed} 个地点没有名称，已跳过")
    return {"body": out, "summary": f"导入 {len(cleaned)} 个地点，新增 {added} 个（去重 {len(cleaned) - added} 个），地点库现有 {len(merged)} 个。日程的 location 填地点名即可匹配。",
            "warnings": warnings, "places": cleaned}
