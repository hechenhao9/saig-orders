"""SQLite 持久化：店铺、顾客留言、顾客提问记录（data/30/shop.db）。"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = Path(os.environ.get("SAIG30_DATA") or ROOT / "data" / "30")
_LOCK = threading.Lock()


def _conn() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DATA / "shop.db", timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE IF NOT EXISTS shops(id TEXT PRIMARY KEY, data TEXT, created REAL, published REAL,
        build_seconds REAL, views INTEGER DEFAULT 0, sample INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, shop_id TEXT, name TEXT, contact TEXT,
        text TEXT, question TEXT, ts REAL, done INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY AUTOINCREMENT, shop_id TEXT, q TEXT, answer TEXT,
        intent TEXT, unknown INTEGER, ts REAL);
    """)
    return c


_local = threading.local()
_GEN = 0


def db() -> sqlite3.Connection:
    """每个线程一个连接：sqlite3 连接不能被线程池里的多个请求同时使用。"""
    if getattr(_local, "gen", None) != _GEN:          # 首次使用，或测试里换了数据目录
        _local.con, _local.gen = _conn(), _GEN
    return _local.con


def reset_for_tests(path: Path) -> None:
    global _GEN, DATA
    DATA = Path(path)
    _GEN += 1


def slugify(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9-]", "", name.lower())[:20] or "shop"
    return f"{base}-{int(time.time() * 1000) % 100000:05d}"


def save_shop(shop: dict, build_seconds: float | None = None, sample: bool = False) -> dict:
    now = time.time()
    with _LOCK:
        c = db()
        row = c.execute("SELECT created, build_seconds, views FROM shops WHERE id=?", (shop["id"],)).fetchone()
        if row:
            c.execute("UPDATE shops SET data=?, published=? WHERE id=?",
                      (json.dumps(shop, ensure_ascii=False), now, shop["id"]))
        else:
            c.execute("INSERT INTO shops(id,data,created,published,build_seconds,views,sample) VALUES(?,?,?,?,?,0,?)",
                      (shop["id"], json.dumps(shop, ensure_ascii=False), now, now, build_seconds, int(sample)))
        c.commit()
    return get_shop(shop["id"])


def get_shop(sid: str) -> dict | None:
    r = db().execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone()
    if not r:
        return None
    d = json.loads(r["data"])
    d.update(id=r["id"], views=r["views"], build_seconds=r["build_seconds"], created=r["created"],
             published=r["published"], sample=bool(r["sample"]))
    return d


def list_shops() -> list[dict]:
    out = []
    for r in db().execute("SELECT id FROM shops ORDER BY sample DESC, created ASC").fetchall():
        s = get_shop(r["id"])
        st = db().execute("SELECT COUNT(*) n, SUM(unknown) u FROM questions WHERE shop_id=?", (r["id"],)).fetchone()
        m = db().execute("SELECT COUNT(*) n, SUM(done=0) open FROM messages WHERE shop_id=?", (r["id"],)).fetchone()
        s.update(questions=st["n"], unknown_questions=st["u"] or 0, messages=m["n"], open_messages=m["open"] or 0)
        out.append(s)
    return out


def delete_shop(sid: str) -> None:
    with _LOCK:
        db().execute("DELETE FROM shops WHERE id=?", (sid,))
        db().commit()


def add_view(sid: str) -> int:
    with _LOCK:
        db().execute("UPDATE shops SET views=views+1 WHERE id=?", (sid,))
        db().commit()
    r = db().execute("SELECT views FROM shops WHERE id=?", (sid,)).fetchone()
    return r["views"] if r else 0


def log_question(sid: str, q: str, a: dict) -> None:
    with _LOCK:
        db().execute("INSERT INTO questions(shop_id,q,answer,intent,unknown,ts) VALUES(?,?,?,?,?,?)",
                     (sid, q[:200], a["answer"], a["intent"], int(a["unknown"]), time.time()))
        db().commit()


def add_message(sid: str, name: str, contact: str, text: str, question: str = "") -> int:
    with _LOCK:
        cur = db().execute("INSERT INTO messages(shop_id,name,contact,text,question,ts) VALUES(?,?,?,?,?,?)",
                           (sid, name[:30], contact[:60], text[:500], question[:200], time.time()))
        db().commit()
        return cur.lastrowid


def inbox(sid: str | None = None) -> dict:
    where, args = ("WHERE shop_id=?", (sid,)) if sid else ("", ())
    msgs = [dict(r) for r in db().execute(f"SELECT * FROM messages {where} ORDER BY ts DESC LIMIT 200", args)]
    w2 = ("WHERE unknown=1 AND shop_id=?", (sid,)) if sid else ("WHERE unknown=1", ())
    unk = [dict(r) for r in db().execute(f"SELECT shop_id, q, COUNT(*) n, MAX(ts) ts FROM questions {w2[0]} GROUP BY shop_id, q ORDER BY n DESC, ts DESC LIMIT 50", w2[1])]
    return {"messages": msgs, "unknown_questions": unk}


def mark_done(mid: int) -> None:
    with _LOCK:
        db().execute("UPDATE messages SET done=1 WHERE id=?", (mid,))
        db().commit()
