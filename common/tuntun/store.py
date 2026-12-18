"""SQLite 持久化（Python 自带 sqlite3，不用装数据库）。重启后互助单、消息、积分、评价都还在。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("TUNTUN_DB", ROOT / "data" / "tuntun.db"))

SCHEMA = """
create table if not exists kv(key text primary key, val text not null);
create table if not exists tasks(id text primary key, val text not null, updated real);
create table if not exists messages(seq integer primary key autoincrement, id text unique, task_id text, frm text, too text, type text, ts real, val text);
create table if not exists asks(id text primary key, owner text, task_id text, state text, val text not null);
create table if not exists audit(seq integer primary key autoincrement, ts real, kind text, who text, val text);
create table if not exists ratings(id integer primary key autoincrement, order_id text, rater text, ratee text, score integer,
  on_time integer, ts real, fee real, minutes real, distance real, source text default 'live');
create table if not exists txns(id text primary key, ts real, kind text, order_id text, memo text, day text);
create table if not exists entries(id integer primary key autoincrement, txn_id text, account text, amount real);
create table if not exists escrow(order_id text primary key, payer text, payee text, amount real, state text, version integer,
  created real, accept_by real, delivered_at real, updated real, title text, history text);
"""


class Store:
    def __init__(self, path: Path = DB_PATH):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)

    def q(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def x(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args)

    def tx(self):
        return _Tx(self)

    def get(self, key, default=None):
        r = self.q("select val from kv where key=?", (key,))
        return json.loads(r[0][0]) if r else default

    def put(self, key, val):
        self.x("insert into kv(key,val) values(?,?) on conflict(key) do update set val=excluded.val", (key, json.dumps(val, ensure_ascii=False)))

    def backup(self, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            b = sqlite3.connect(str(dest))
            self.db.backup(b)
            b.close()
        return dest


class _Tx:
    def __init__(self, s: Store):
        self.s = s

    def __enter__(self):
        self.s.lock.acquire()
        self.s.db.execute("begin immediate")
        return self.s.db

    def __exit__(self, et, ev, tb):
        try:
            self.s.db.execute("rollback" if et else "commit")
        finally:
            self.s.lock.release()
        return False
