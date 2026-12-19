"""#08 特殊装束与遮面提示 — http://127.0.0.1:8008/

Prompts are OFF by default. The duty officer switches them on by hand (optionally only inside set periods, with an
automatic switch-off). Settings and the 30-second candidate memory live in SQLite (data/cover08.db), so a restart keeps
them. Confirmed prompts go to the shared review ledger (data/saig.db, visible on the #10 board).
"""
import json
import os
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402
from saig import db, vision  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
DATA = Path(os.environ.get("SAIG08_DIR") or ROOT / "data")
DATA.mkdir(parents=True, exist_ok=True)
app = make_app(HERE, "#08 特殊装束与遮面提示")
add_ops_routes(app, "08")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"
_lock = threading.Lock()
DEFAULT_SETTINGS = {"enabled": False, "periods": [], "auto_off_hours": 4, "enabled_at": None, "enabled_by": ""}
DAYS = "一二三四五六日"


def _db():
    c = sqlite3.connect(DATA / "cover08.db", timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript("""CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS candidates(id INTEGER PRIMARY KEY, camera TEXT, ts REAL, kind TEXT, hist TEXT, p REAL);
    CREATE TABLE IF NOT EXISTS switch_log(id INTEGER PRIMARY KEY, ts REAL, who TEXT, action TEXT, detail TEXT);""")
    return c


class _PerThreadDb:
    """每个线程一个连接：sqlite3 连接不能被线程池里的多个请求同时使用。用法和连接对象一样（C.execute / C.commit）。"""

    _local = threading.local()

    def _con(self) -> sqlite3.Connection:
        c = getattr(self._local, "con", None)
        if c is None:
            c = self._local.con = _db()
        return c

    def __getattr__(self, name):
        return getattr(self._con(), name)

    def __enter__(self):
        return self._con().__enter__()

    def __exit__(self, *exc):
        return self._con().__exit__(*exc)


C = _PerThreadDb()


def settings() -> dict:
    r = C.execute("SELECT v FROM settings WHERE k='main'").fetchone()
    s = {**DEFAULT_SETTINGS, **(json.loads(r["v"]) if r else {})}
    # automatic switch-off after N hours of manual enabling
    if s["enabled"] and s.get("enabled_at") and s.get("auto_off_hours"):
        if time.time() - s["enabled_at"] > float(s["auto_off_hours"]) * 3600:
            s["enabled"] = False
            _save(s, "系统", "到时自动关闭")
    return s


def _save(s: dict, who: str, action: str):
    with _lock:
        C.execute("INSERT OR REPLACE INTO settings VALUES('main',?)", (json.dumps(s, ensure_ascii=False),))
        C.execute("INSERT INTO switch_log(ts,who,action,detail) VALUES(?,?,?,?)", (time.time(), who, action,
                                                                               json.dumps(s, ensure_ascii=False)))
        C.commit()


def _hm(t: str) -> float:
    h, m = (t or "0:0").split(":")[:2]
    return int(h) + int(m) / 60


def in_periods(periods: list[dict], ts: float) -> tuple[bool, str]:
    """No periods = always while switched on. Periods may cross midnight (20:00–06:00)."""
    if not periods:
        return True, "未设时段：开启期间全天生效"
    d = datetime.fromtimestamp(ts)
    h = d.hour + d.minute / 60
    for p in periods:
        days = p.get("days") or list(range(7))
        a, b = _hm(p.get("from", "00:00")), _hm(p.get("to", "24:00"))
        wd = d.weekday()
        if a <= b:
            ok = wd in days and a <= h < b
        else:  # crosses midnight: the early-morning part belongs to the previous day's period
            ok = (wd in days and h >= a) or (((wd - 1) % 7) in days and h < b)
        if ok:
            return True, f"处于时段 {p.get('from')}–{p.get('to')}"
    return False, "不在设定时段内"


def active(ts: float) -> tuple[bool, str]:
    s = settings()
    if not s["enabled"]:
        return False, "提示未开启（默认关闭，需值班人员手动开启）"
    return in_periods(s["periods"], ts)


@app.get("/api/settings")
def get_settings():
    s = settings()
    on, why = active(time.time())
    log = [dict(r) for r in C.execute("SELECT ts,who,action FROM switch_log ORDER BY id DESC LIMIT 10")]
    for x in log:
        x["time"] = datetime.fromtimestamp(x["ts"]).strftime("%m-%d %H:%M:%S")
    return {**s, "active_now": on, "why": why, "log": log}


@app.post("/api/settings")
def put_settings(body: dict):
    s = settings()
    who = (body.get("who") or "值班员").strip()[:20]
    acts = []
    if "enabled" in body and bool(body["enabled"]) != s["enabled"]:
        s["enabled"] = bool(body["enabled"])
        s["enabled_at"] = time.time() if s["enabled"] else None
        s["enabled_by"] = who if s["enabled"] else ""
        acts.append("开启提示" if s["enabled"] else "关闭提示")
    if "periods" in body:
        ps = []
        for p in body["periods"][:12]:
            days = sorted({int(d) for d in p.get("days", range(7)) if 0 <= int(d) <= 6})
            for k in ("from", "to"):
                _hm(p.get(k, "00:00"))  # validates
            ps.append({"days": days, "from": p.get("from", "00:00"), "to": p.get("to", "24:00")})
        s["periods"] = ps
        acts.append("修改时段")
    if "auto_off_hours" in body:
        s["auto_off_hours"] = max(0.0, min(24.0, float(body["auto_off_hours"] or 0)))
        acts.append("修改自动关闭")
    _save(s, who, "、".join(acts) or "保存")
    return get_settings()


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8")) if (SAMPLES / "manifest.json").exists() else {"images": []}
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


def _recent(camera: str, ts: float) -> list[dict]:
    rows = C.execute("SELECT ts,kind,hist,p FROM candidates WHERE camera=? AND ts BETWEEN ? AND ?",
                     (camera, ts - 60, ts)).fetchall()
    return [{"ts": r["ts"], "kind": r["kind"], "hist": json.loads(r["hist"]), "p": r["p"]} for r in rows]


def process(img: Image.Image, camera: str, ts: float, cfg: dict, demo: bool, ledger: bool = True) -> dict:
    r = engine.analyze(img, cfg)
    on, why_on = active(ts)
    prev = _recent(camera, ts)
    confirmed = set()
    for i, p in enumerate(r["people"]):
        st = []
        for k in p["kinds"]:
            m = engine.match_previous(p, k, ts, prev, cfg)
            if m:
                confirmed.add(i)
                st.append({"kind": k, "state": "确认", "why": f"{m['dt']} 秒前同机位也出现，衣着颜色相似度 {m['sim']:.2f}"})
            else:
                st.append({"kind": k, "state": "候选", "why": "先记为候选，30 秒内同一机位再出现且衣着颜色相近才提示"})
        p["status"] = st
    with _lock:
        for p in r["people"]:
            for k in p["kinds"]:
                C.execute("INSERT INTO candidates(camera,ts,kind,hist,p) VALUES(?,?,?,?,?)",
                          (camera, ts, k, json.dumps(p["hist"]), p["cover_p"] if k == engine.KIND_COVER else p["big_p"]))
        C.execute("DELETE FROM candidates WHERE ts < ?", (time.time() - 86400 * 2,))
        C.commit()
    vis = engine.render(img, r, confirmed)
    alerts = []
    if confirmed and on and ledger:
        snap = db.save_snapshot(vis, "08")
        for i in sorted(confirmed):
            p = r["people"][i]
            z = db.save_snapshot(engine.zoom(img, p), "08zoom")
            kinds = [s["kind"] for s in p["status"] if s["state"] == "确认"]
            pr = max(p["cover_p"] if k == engine.KIND_COVER else p["big_p"] for k in kinds)
            alerts.append(db.add_alert("08", "、".join(kinds), camera, 2, f"需人工看一眼：{'、'.join(kinds)}（{pr * 100:.0f}%）",
                                       {"kinds": kinds, "cover_p": p["cover_p"], "big_p": p["big_p"], "box": p["box"],
                                        "looks_head": p["looks_head"], "looks_body": p["looks_body"],
                                        "why": [s["why"] for s in p["status"]],
                                        "note": "只判断头部是否被整体遮挡和是否携带超大包裹；不做人脸识别，头部已打码；须人工复核"},
                                       [snap, z], demo=demo, ts=ts))
    for p in r["people"]:
        p.pop("hist", None)
    zooms = [vision.to_data_url(engine.zoom(img, p)) for p in r["people"] if p["kinds"]]
    return {**r, "image": vision.to_data_url(vis), "zooms": zooms, "active": on, "active_why": why_on,
            "confirmed": len(confirmed), "alerts": alerts, "camera": camera,
            "time": datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S"),
            "note": "辅助提示 · 待人工复核：只看头部是否被整体遮挡、是否携带超大包裹；汉服、cosplay、帽子口罩、墨镜、头盔属正常装束"}


@app.post("/api/analyze")
def analyze(body: dict):
    if PRODUCTION and body.get("sample"):
        raise HTTPException(403, "生产模式下不使用演示图片")
    ts = float(body.get("ts") or time.time())
    return process(load_image(body, SAMPLES), (body.get("camera") or "老街北口").strip(), ts, body.get("cfg") or {},
                   bool(body.get("sample")), bool(body.get("ledger", True)))


@app.post("/api/sequence")
def sequence(body: dict):
    """Several frames of one camera in time order (e.g. the same scene 5 s apart) -> one result per frame."""
    t0 = float(body.get("ts") or time.time())
    out = []
    for k, it in enumerate(body.get("items", [])[:10]):
        ts = t0 + float(it.get("dt", 5 * k))
        if PRODUCTION and it.get("sample"):
            raise HTTPException(403, "生产模式下不使用演示图片")
        img = load_image(it, SAMPLES)
        if it.get("shift"):  # demo: second frame = same scene, the person moved a little
            dx = int(img.width * 0.02)
            img = img.crop((dx, 0, img.width, img.height)).resize(img.size)
        out.append(process(img, (body.get("camera") or "老街北口").strip(), ts, body.get("cfg") or {}, bool(it.get("sample"))))
    return {"frames": out}


@app.post("/api/batch")
def batch(body: dict):
    out, t0 = [], time.perf_counter()
    for it in body.get("items", [])[:200]:
        r = engine.analyze(load_image(it, SAMPLES), body.get("cfg") or {})
        kinds = sorted({k for p in r["people"] for k in p["kinds"]})
        best = max(r["people"], key=lambda p: max(p["cover_p"], p["big_p"]), default=None)
        out.append({"name": it.get("name") or it.get("sample"), "truth": it.get("truth"), "kinds": kinds, "ms": r["ms"],
                    "people": len(r["people"]), "cover_p": best["cover_p"] if best else 0, "big_p": best["big_p"] if best else 0,
                    "looks": f"{best['looks_head']} / {best['looks_body']}" if best else "画面里没有人"})
    return {"rows": out, "s": round(time.perf_counter() - t0, 1)}


@app.post("/api/candidates/clear")
def clear_candidates():
    with _lock:
        C.execute("DELETE FROM candidates")
        C.commit()
    return {"ok": True}


def _warm():
    threading.Thread(target=engine.warmup, daemon=True).start()

app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8008)
