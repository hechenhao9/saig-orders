"""One local SQLite file for all public-safety apps: every prompt lands here and #10 reviews it.

Data never leaves the machine. Snapshots are saved as JPEG files next to the database.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from PIL import Image

from .vision import ROOT

DATA = ROOT / "data"
SNAP = DATA / "snapshots"
DB = DATA / "saig.db"
_lock = threading.Lock()

STATUSES = ["待复核", "确认", "误报", "已处置"]


def conn() -> sqlite3.Connection:
    DATA.mkdir(exist_ok=True)
    SNAP.mkdir(exist_ok=True)
    c = sqlite3.connect(DB, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS alerts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, order_no TEXT, kind TEXT, camera TEXT,
        level INTEGER, title TEXT, detail TEXT, snapshots TEXT, status TEXT DEFAULT '待复核',
        note TEXT DEFAULT '', reviewer TEXT DEFAULT '', reviewed_ts REAL, demo INTEGER DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cameras(
        name TEXT PRIMARY KEY, url TEXT, location TEXT, x REAL, y REAL, orders TEXT, enabled INTEGER DEFAULT 1)""")
    return c


def save_snapshot(img: Image.Image, tag: str) -> str:
    SNAP.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}-{int(time.time() * 1000) % 1000:03d}.jpg"
    img.convert("RGB").save(SNAP / name, quality=85)
    return name


def add_alert(order_no: str, kind: str, camera: str, level: int, title: str, detail: dict,
              snapshots: list[str], demo: bool = False, ts: float | None = None) -> int:
    with _lock:
        c = conn()
        cur = c.execute(
            "INSERT INTO alerts(ts,order_no,kind,camera,level,title,detail,snapshots,demo) VALUES(?,?,?,?,?,?,?,?,?)",
            (ts or time.time(), order_no, kind, camera, level, title, json.dumps(detail, ensure_ascii=False),
             json.dumps(snapshots), int(demo)))
        c.commit()
        return cur.lastrowid


def list_alerts(limit: int = 200, order_no: str | None = None, status: str | None = None,
                since: float | None = None, include_demo: bool = True) -> list[dict]:
    q, a = "SELECT * FROM alerts WHERE 1=1", []
    if order_no:
        q += " AND order_no=?"; a.append(order_no)
    if status:
        q += " AND status=?"; a.append(status)
    if since:
        q += " AND ts>=?"; a.append(since)
    if not include_demo:
        q += " AND demo=0"
    q += " ORDER BY ts DESC LIMIT ?"; a.append(limit)
    rows = conn().execute(q, a).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = json.loads(d["detail"] or "{}")
        d["snapshots"] = json.loads(d["snapshots"] or "[]")
        out.append(d)
    return out


def review(alert_id: int, status: str, note: str = "", reviewer: str = "值班员") -> None:
    if status not in STATUSES:
        raise ValueError(status)
    with _lock:
        c = conn()
        c.execute("UPDATE alerts SET status=?, note=?, reviewer=?, reviewed_ts=? WHERE id=?",
                  (status, note, reviewer, time.time(), alert_id))
        c.commit()
