"""蜂鸟项目存储：项目数据在 SQLite（data/fengniao/fengniao.db），图片和导出文件在 data/fengniao/projects/<pid>/。

表结构：
    projects(id 主键, name, title, venue, total_fen, points, created, updated, data JSON)
    project_log(id 自增, pid, at, action, total_fen)   —— 每次保存追加一行，可追溯报价变化
WAL 模式，多页面并发读写安全；旧版本留下的 project.json 首次启动时自动导入。数据不出本机。
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from . import art, catalog, planner

DATA = catalog.DATA
PROJ = DATA / "projects"
DB_PATH = DATA / "fengniao.db"
_lock = threading.Lock()
_local = threading.local()          # 每个线程一个连接：FastAPI 线程池并发读图时互不干扰
_ready = False

SCHEMA = """
create table if not exists projects(
  id text primary key, name text, title text, venue text, total_fen integer, points integer,
  created real, updated real, data text not null);
create index if not exists projects_updated on projects(updated desc);
create table if not exists project_log(
  id integer primary key autoincrement, pid text not null, at real not null, action text, total_fen integer);
create index if not exists project_log_pid on project_log(pid, at);
"""


def _connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("pragma journal_mode=wal")
    return c


def db() -> sqlite3.Connection:
    """当前线程自己的连接。sqlite3 的连接对象不能被多个线程同时使用（会报 InterfaceError 或读到半条数据），
    所以不共用；WAL 模式下多个连接可以同时读，写入仍由 _lock 串行。建表和旧数据导入全进程只做一次。"""
    global _ready
    c = getattr(_local, "con", None)
    if c is None:
        DATA.mkdir(parents=True, exist_ok=True)
        c = _local.con = _connect()
    if not _ready:
        with _lock:
            if not _ready:
                c.executescript(SCHEMA)
                _import_legacy_json(c)
                _ready = True
    return c


def _import_legacy_json(c: sqlite3.Connection) -> None:
    """一次性导入旧版 data/fengniao/projects/<pid>/project.json（导入后改名为 .imported 备查）。"""
    if not PROJ.exists():
        return
    for f in PROJ.glob("*/project.json"):
        try:
            p = json.loads(f.read_text("utf-8"))
            _write(c, p, "导入旧版 JSON")
            f.rename(f.with_suffix(".json.imported"))
        except (json.JSONDecodeError, KeyError, OSError):
            continue


def _write(c: sqlite3.Connection, p: dict, action: str) -> None:
    total = p.get("quote", {}).get("total_fen")
    c.execute("insert into projects(id,name,title,venue,total_fen,points,created,updated,data) values(?,?,?,?,?,?,?,?,?) "
              "on conflict(id) do update set name=excluded.name,title=excluded.title,venue=excluded.venue,"
              "total_fen=excluded.total_fen,points=excluded.points,updated=excluded.updated,data=excluded.data",
              (p["id"], p.get("name"), p.get("brief", {}).get("title"), p.get("venue", {}).get("name"), total,
               len(p.get("points", [])), p.get("created"), p.get("updated"), json.dumps(p, ensure_ascii=False)))
    c.execute("insert into project_log(pid,at,action,total_fen) values(?,?,?,?)", (p["id"], time.time(), action, total))


def pdir(pid: str) -> Path:
    """项目的文件目录（效果图、现场照片、画面稿）。"""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid or ""):
        raise KeyError(pid)
    return PROJ / pid


def list_projects() -> list[dict]:
    rows = db().execute("select id,name,venue,created,updated,total_fen,points,title from projects order by updated desc").fetchall()
    return [dict(r) for r in rows]


def exists(pid: str) -> bool:
    return db().execute("select 1 from projects where id=?", (pid,)).fetchone() is not None


def load(pid: str) -> dict:
    pdir(pid)  # 校验 id
    r = db().execute("select data from projects where id=?", (pid,)).fetchone()
    if not r:
        raise KeyError(pid)
    return json.loads(r["data"])


def save(p: dict, action: str = "保存") -> dict:
    p["updated"] = time.time()
    pdir(p["id"]).mkdir(parents=True, exist_ok=True)
    with _lock:
        c = db()
        c.execute("begin immediate")
        try:
            _write(c, p, action)
            c.execute("commit")
        except Exception:
            c.execute("rollback")
            raise
    return p


def delete(pid: str) -> None:
    import shutil

    with _lock:
        db().execute("delete from projects where id=?", (pid,))
        db().execute("insert into project_log(pid,at,action) values(?,?,?)", (pid, time.time(), "删除"))
    shutil.rmtree(pdir(pid), ignore_errors=True)


def history(pid: str) -> list[dict]:
    return [dict(r) for r in db().execute("select at,action,total_fen from project_log where pid=? order by at", (pid,))]


def new_id(prefix="P") -> str:
    return time.strftime(f"{prefix}%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def create(venue: dict, brief: dict, name: str | None = None, pid: str | None = None, slim: bool = False) -> dict:
    t0 = time.time()
    brief = dict(brief)
    brief.setdefault("venue_name", venue.get("name"))
    if not brief.get("place"):
        brief["place"] = venue.get("name", "").replace("（示例场地）", "")
    prices = catalog.load_prices()
    if slim:
        plan, _ = planner.slim_to_budget(venue, brief, prices)
    else:
        plan = planner.make_plan(venue, brief, prices)
    p = {"id": pid or new_id(), "name": name or brief.get("title") or "未命名项目", "created": t0, "venue": venue,
         "brief": brief, **plan, "site_token": secrets.token_urlsafe(8), "timings": {"start": t0, "plan_done": time.time()},
         "renders": [], "photos": [], "checkins": [], "art_overrides": {}}
    return save(p, "新建")


def update_points(pid: str, points: list[dict]) -> dict:
    p = load(pid)
    by = {q["code"]: q for q in p["points"]}
    for q in points:
        if q.get("code") in by:
            o = by[q["code"]]
            for k in ("x", "y", "rot", "w", "d", "h", "qty", "name", "face", "zone"):
                if k in q:
                    o[k] = q[k]
    for q in points:
        if q.get("_delete") and q.get("code") in by:
            p["points"] = [x for x in p["points"] if x["code"] != q["code"]]
    planner.recompute(p)
    return save(p)


def art_file(pid: str, item_no: str, px_long: int = 1600) -> Path:
    """Design draft PNG for one printed material (cached). An uploaded override always wins."""
    p = load(pid)
    d = pdir(pid) / "art"
    d.mkdir(exist_ok=True)
    ov = p.get("art_overrides", {}).get(item_no)
    if ov and (d / ov).exists():
        return d / ov
    it = next((i for i in art.print_items(p) if i["item_no"] == item_no), None)
    if not it:
        raise KeyError(item_no)
    import hashlib

    key = hashlib.md5(json.dumps([p["brief"], it["w"], it["h"], it["point_name"]], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:8]
    f = d / f"{item_no}_{px_long}_{key}.png"
    if f.exists():
        return f
    img = art.render(it["kind"], it["point_name"], (it["w"], it["h"]), p["brief"], px_long=px_long)
    tmp = f.with_name(f"{f.stem}.{os.getpid()}.{threading.get_ident()}.part")   # 先写临时文件再改名：
    img.save(tmp, "PNG")                                                        # #26–#29 同时取图时不会读到写了一半的 PNG
    os.replace(tmp, f)
    return f


def art_for_point(pid: str, code: str, px_long: int = 1200) -> Path | None:
    p = load(pid)
    for g in p.get("bom", []):
        if code in g.get("points", []):
            try:
                return art_file(pid, g["item_no"], px_long)
            except KeyError:
                return None
    return None


def ensure_samples() -> list[str]:
    """Create the two example projects once, so every page has data on first start."""
    from .venue import SAMPLES

    made = []
    for vid, v in SAMPLES.items():
        pid = f"demo-{vid}"
        if exists(pid):
            continue
        venue = {k: v[k] for k in ("id", "name", "width", "depth", "height", "doors", "columns", "note")}
        create(venue, planner.parse_brief(v["brief"]), pid=pid)
        made.append(pid)
    return made
