"""Projects on local disk: data/fengniao/projects/<pid>/project.json plus its files. Nothing leaves the machine."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

from . import art, catalog, planner

DATA = catalog.DATA
PROJ = DATA / "projects"
_lock = threading.Lock()


def pdir(pid: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid or ""):
        raise KeyError(pid)
    return PROJ / pid


def list_projects() -> list[dict]:
    out = []
    if PROJ.exists():
        for d in PROJ.iterdir():
            f = d / "project.json"
            if f.exists():
                try:
                    p = json.loads(f.read_text("utf-8"))
                except json.JSONDecodeError:
                    continue
                out.append({"id": p["id"], "name": p.get("name"), "venue": p["venue"]["name"], "created": p.get("created"),
                            "updated": p.get("updated"), "total_fen": p.get("quote", {}).get("total_fen"),
                            "points": len(p.get("points", [])), "title": p.get("brief", {}).get("title")})
    return sorted(out, key=lambda x: x.get("updated") or 0, reverse=True)


def load(pid: str) -> dict:
    f = pdir(pid) / "project.json"
    if not f.exists():
        raise KeyError(pid)
    return json.loads(f.read_text("utf-8"))


def save(p: dict) -> dict:
    p["updated"] = time.time()
    d = pdir(p["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "project.json.tmp"
    with _lock:
        tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(d / "project.json")
    return p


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
    return save(p)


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
    img.save(f, "PNG")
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
        if (pdir(pid) / "project.json").exists():
            continue
        venue = {k: v[k] for k in ("id", "name", "width", "depth", "height", "doors", "columns", "note")}
        create(venue, planner.parse_brief(v["brief"]), pid=pid)
        made.append(pid)
    return made
