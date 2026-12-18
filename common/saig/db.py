"""One local SQLite file for all public-safety apps: every prompt lands here and #10 reviews it.

Data never leaves the machine. Snapshots are saved as JPEG files next to the database.
"""
from __future__ import annotations

import hashlib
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
    # Append-only review log: every status change keeps who/when/before/after/note, chained by SHA-256
    # so a deleted or edited row breaks verification (#10 shows it).
    c.execute("""CREATE TABLE IF NOT EXISTS audit(
        id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id INTEGER, ts REAL, actor TEXT, action TEXT,
        from_status TEXT, to_status TEXT, note TEXT, device TEXT, prev_hash TEXT, hash TEXT)""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END""")
    return c


def _audit_hash(prev: str, row: dict) -> str:
    body = json.dumps({k: row[k] for k in ("alert_id", "ts", "actor", "action", "from_status", "to_status", "note",
                                           "device")}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256((prev + body).encode()).hexdigest()


def _append_audit(c: sqlite3.Connection, alert_id: int, actor: str, action: str, from_status: str | None,
                  to_status: str | None, note: str = "", device: str = "", ts: float | None = None) -> dict:
    last = c.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = last["hash"] if last else "0" * 64
    row = {"alert_id": alert_id, "ts": round(ts or time.time(), 3), "actor": actor or "值班员", "action": action,
           "from_status": from_status, "to_status": to_status, "note": note or "", "device": device or ""}
    row["prev_hash"], row["hash"] = prev, _audit_hash(prev, row)
    c.execute("INSERT INTO audit(alert_id,ts,actor,action,from_status,to_status,note,device,prev_hash,hash) "
              "VALUES(:alert_id,:ts,:actor,:action,:from_status,:to_status,:note,:device,:prev_hash,:hash)", row)
    return row


def audit_for(alert_id: int) -> list[dict]:
    return [dict(r) for r in conn().execute("SELECT * FROM audit WHERE alert_id=? ORDER BY id", (alert_id,))]


def verify_audit() -> dict:
    """Recompute the hash chain; returns the first broken row if anything was tampered with."""
    prev, n = "0" * 64, 0
    for r in conn().execute("SELECT * FROM audit ORDER BY id"):
        d = dict(r)
        if d["prev_hash"] != prev or _audit_hash(prev, d) != d["hash"]:
            return {"ok": False, "rows": n, "broken_at": d["id"]}
        prev, n = d["hash"], n + 1
    return {"ok": True, "rows": n, "head": prev}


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
        _append_audit(c, cur.lastrowid, f"#{order_no} 系统", "生成提示", None, "待复核", title, "自动", ts)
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


def get_alert(alert_id: int) -> dict | None:
    r = conn().execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["detail"] = json.loads(d["detail"] or "{}")
    d["snapshots"] = json.loads(d["snapshots"] or "[]")
    return d


def review(alert_id: int, status: str, note: str = "", reviewer: str = "值班员", device: str = "",
           ts: float | None = None) -> dict:
    """Change an alert's status and append the change to the audit chain (old notes are never overwritten)."""
    if status not in STATUSES:
        raise ValueError(status)
    with _lock:
        c = conn()
        r = c.execute("SELECT status FROM alerts WHERE id=?", (alert_id,)).fetchone()
        if not r:
            raise KeyError(alert_id)
        now = ts or time.time()
        c.execute("UPDATE alerts SET status=?, note=?, reviewer=?, reviewed_ts=? WHERE id=?",
                  (status, note, reviewer, now, alert_id))
        row = _append_audit(c, alert_id, reviewer, "复核" if status in ("确认", "误报") else
                            ("处置" if status == "已处置" else "退回"), r["status"], status, note, device, now)
        c.commit()
        return row
