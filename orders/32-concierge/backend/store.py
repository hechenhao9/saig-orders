"""SQLite persistence for conversations, messages and front-desk tickets (#32).

Only redacted text ever reaches this module: callers pass `engine.redact`-ed strings, and
`add_message` / `create_ticket` redact again as a second guard. No ID/passport field exists.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import engine

ROOT = Path(__file__).resolve().parents[3]
LOCK = threading.Lock()

SCHEMA = """
create table if not exists conv(sid text primary key, lang text, created real);
create table if not exists msg(id integer primary key autoincrement, sid text, role text, text text,
    meta text, ts real);
create table if not exists ticket(id integer primary key autoincrement, sid text, room text, lang text,
    reason text, urgent text, status text, created real, accepted real, first_reply real, done real,
    staff text, rating integer, summary text);
create index if not exists msg_sid on msg(sid, id);
"""


def db_path() -> Path:
    p = Path(os.environ.get("CONCIERGE_DB") or ROOT / "data" / "32" / "concierge.db")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _con():
    c = sqlite3.connect(db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def new_sid() -> str:
    return uuid.uuid4().hex[:12]


def ensure_conv(sid: str | None, lang: str) -> str:
    sid = "".join(ch for ch in (sid or "") if ch.isalnum())[:32] or new_sid()
    with LOCK, _con() as c:
        c.execute("insert or ignore into conv(sid, lang, created) values(?,?,?)", (sid, lang, time.time()))
    return sid


def add_message(sid: str, role: str, text: str, meta: dict | None = None) -> dict:
    text, _ = engine.redact(text)          # second guard: nothing ID-like is ever written
    ts = time.time()
    with LOCK, _con() as c:
        cur = c.execute("insert into msg(sid, role, text, meta, ts) values(?,?,?,?,?)",
                        (sid, role, text, json.dumps(meta or {}, ensure_ascii=False), ts))
        mid = cur.lastrowid
    return {"id": mid, "sid": sid, "role": role, "text": text, "meta": meta or {}, "ts": ts}


def messages(sid: str, after: int = 0, limit: int = 200) -> list[dict]:
    with _con() as c:
        rows = c.execute("select * from msg where sid=? and id>? order by id limit ?", (sid, after, limit)).fetchall()
    return [{"id": r["id"], "role": r["role"], "text": r["text"], "meta": json.loads(r["meta"] or "{}"), "ts": r["ts"]}
            for r in rows]


def _ticket(r) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    d["wait_accept_s"] = round(d["accepted"] - d["created"], 1) if d["accepted"] else None
    d["wait_reply_s"] = round(d["first_reply"] - d["created"], 1) if d["first_reply"] else None
    d["handle_s"] = round(d["done"] - d["created"], 1) if d["done"] else None
    return d


def open_ticket(sid: str) -> dict | None:
    with _con() as c:
        r = c.execute("select * from ticket where sid=? and status!='done' order by id desc limit 1", (sid,)).fetchone()
    return _ticket(r)


def latest_ticket(sid: str) -> dict | None:
    with _con() as c:
        r = c.execute("select * from ticket where sid=? order by id desc limit 1", (sid,)).fetchone()
    return _ticket(r)


def get_ticket(tid: int) -> dict | None:
    with _con() as c:
        return _ticket(c.execute("select * from ticket where id=?", (tid,)).fetchone())


def clean_room(room: str | None) -> str:
    room = (room or "").strip()[:12]
    room, n = engine.redact(room)
    if n:
        return ""
    return "".join(ch for ch in room if ch.isalnum() or ch in "-#")[:8]


def create_ticket(sid: str, lang: str, reason: str, room: str = "", urgent: str | None = None,
                  summary: str = "") -> tuple[dict, bool]:
    """Create a ticket unless one is already open for this conversation (then upgrade it if urgent)."""
    t = open_ticket(sid)
    room = clean_room(room)
    summary, _ = engine.redact(summary[:200])
    if t:
        with LOCK, _con() as c:
            if urgent and not t["urgent"]:
                c.execute("update ticket set urgent=?, reason=? where id=?", (urgent, reason, t["id"]))
            if room and not t["room"]:
                c.execute("update ticket set room=? where id=?", (room, t["id"]))
        return get_ticket(t["id"]), False
    with LOCK, _con() as c:
        cur = c.execute("insert into ticket(sid, room, lang, reason, urgent, status, created, summary) "
                        "values(?,?,?,?,?,?,?,?)", (sid, room, lang, reason, urgent, "sent", time.time(), summary))
        tid = cur.lastrowid
    return get_ticket(tid), True


def set_room(tid: int, room: str):
    with LOCK, _con() as c:
        c.execute("update ticket set room=? where id=?", (clean_room(room), tid))


def accept(tid: int, staff: str) -> dict | None:
    with LOCK, _con() as c:
        c.execute("update ticket set status='accepted', accepted=coalesce(accepted, ?), staff=? where id=? and status='sent'",
                  (time.time(), staff, tid))
    return get_ticket(tid)


def mark_reply(tid: int):
    with LOCK, _con() as c:
        c.execute("update ticket set first_reply=coalesce(first_reply, ?) where id=?", (time.time(), tid))


def done(tid: int) -> dict | None:
    now = time.time()
    with LOCK, _con() as c:
        c.execute("update ticket set status='done', done=?, accepted=coalesce(accepted, ?) where id=? and status!='done'",
                  (now, now, tid))
    return get_ticket(tid)


def rate(tid: int, sid: str, stars: int) -> bool:
    stars = max(1, min(5, int(stars)))
    with LOCK, _con() as c:
        cur = c.execute("update ticket set rating=? where id=? and sid=? and status='done'", (stars, tid, sid))
        return cur.rowcount == 1


def tickets(limit: int = 100) -> list[dict]:
    with _con() as c:
        rows = c.execute("select * from ticket order by case status when 'sent' then 0 when 'accepted' then 1 else 2 end, "
                         "case when urgent is null then 1 else 0 end, id desc limit ?", (limit,)).fetchall()
    return [_ticket(r) for r in rows]


def stats() -> dict:
    with _con() as c:
        rows = [dict(r) for r in c.execute("select * from ticket").fetchall()]
    acc = [r["accepted"] - r["created"] for r in rows if r["accepted"]]
    rep = [r["first_reply"] - r["created"] for r in rows if r["first_reply"]]
    rated = [r["rating"] for r in rows if r["rating"]]
    return {"total": len(rows), "open": sum(r["status"] != "done" for r in rows),
            "done": sum(r["status"] == "done" for r in rows),
            "avg_accept_s": round(sum(acc) / len(acc), 1) if acc else None,
            "avg_reply_s": round(sum(rep) / len(rep), 1) if rep else None,
            "avg_rating": round(sum(rated) / len(rated), 2) if rated else None}


def purge(sids: list[str]):
    """Remove self-test conversations so they never clutter the real desk queue."""
    with LOCK, _con() as c:
        for sid in sids:
            c.execute("delete from msg where sid=?", (sid,))
            c.execute("delete from ticket where sid=?", (sid,))
            c.execute("delete from conv where sid=?", (sid,))
