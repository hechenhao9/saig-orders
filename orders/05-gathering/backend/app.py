"""#05 异常聚集识别 — local web app (http://127.0.0.1:8005/)."""
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from saig import db  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402
from saig.stream import Registry  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
app = make_app(HERE, "#05 异常聚集识别")
add_ops_routes(app, "05")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"
REG = Registry()
LIVE: dict[str, dict] = {}
LOCK = threading.Lock()


def _start(body: dict) -> float:
    s = body.get("start")
    if not s:
        return time.time()
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except ValueError:
        raise HTTPException(400, "起始时间格式应为 YYYY-MM-DDTHH:MM")


def _title(e: dict) -> str:
    if e["kind"] == "围聚":
        return f"围聚：{e['n']} 人在同一处停留 {engine.fmt_dur(e['dwell_s'])}"
    return f"人数突增（{e['area']}）：近 1 分钟平均 {e['recent']} 人，基线 {e['base']} 人，+{e['rise']}"


def _record(camera: str, img, r: dict, ts: float, demo: bool, cfg: dict) -> list[int]:
    """Each new event -> one ledger entry with an annotated still + an evidence card (still + count curve)."""
    if not r["events"]:
        return []
    vis = engine.render_pil(img, r, cfg)
    ids = []
    for e in r["events"]:
        snap = db.save_snapshot(vis, "05")
        card = db.save_snapshot(engine.evidence_card(vis, e, camera, ts, demo), "05card")
        level = 3 if (e["kind"] == "人数突增" and e["rise"] >= 2 * float(cfg["surge_add"])) or \
            (e["kind"] == "围聚" and e["n"] >= 2 * int(cfg["min_people"])) else 2
        detail = {k: e.get(k) for k in ("kind", "rule", "n", "dwell_s", "radius_m", "center_px", "area", "recent",
                                         "base", "rise", "slope", "curve", "cluster_curve", "baseline", "eid")}
        detail["params"] = {k: cfg[k] for k in ("eps_m", "min_people", "dwell_s", "surge_add", "surge_ratio", "slope_min")}
        detail["note"] = "辅助提示 · 待人工复核；不含人脸和身份信息"
        ids.append(db.add_alert("05", e["kind"], camera, level, _title(e), detail, [snap, card], demo=demo, ts=ts))
    return ids


def _slim(r: dict, t: float, ts: float) -> dict:
    return {"t": t, "clock": datetime.fromtimestamp(ts).strftime("%H:%M:%S"), "counts": r["counts"], "ms": r["ms"],
            "image": r["image"], "surge": r["surge"], "time_whitelist": r["time_whitelist"], "ground": r["ground"],
            "clusters": [{k: c[k] for k in ("n", "dwell_s", "status", "center_px", "radius_m")} for c in r["clusters"]],
            "events": [{k: e.get(k) for k in ("kind", "n", "dwell_s", "rule", "area", "curve", "cluster_curve", "baseline")}
                       for e in r["events"]],
            "suppressed": r["suppressed"]}


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8"))
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    if m["eval"]:
        m["eval"]["main"].pop("alert_list", None)
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


@app.post("/api/analyze")
def analyze(body: dict):
    """Single still: counts, candidate clusters (dwell needs a sequence), whitelist zones / period."""
    if PRODUCTION and body.get("sample"):
        raise HTTPException(403, "生产模式下不使用演示图片")
    img = load_image(body, SAMPLES)
    st = engine.GatherState(body.get("cfg") or {})
    ts = _start(body)
    r = st.step(img, ts)
    return _slim(r, 0, ts)


@app.post("/api/sequence")
def sequence(body: dict):
    """Frames ({sample|image, t}) through one camera state; start = wall-clock time of t=0 (for 白名单时段)."""
    if PRODUCTION and any(f.get("sample") for f in body.get("frames", [])):
        raise HTTPException(403, "生产模式下不使用演示图片")
    cfg = {**engine.DEFAULT_CFG, **(body.get("cfg") or {})}
    st = engine.GatherState(cfg)
    t0 = _start(body)
    out, alert_ids = [], []
    for i, f in enumerate(body.get("frames", [])[:400]):
        img = load_image(f, SAMPLES)
        t = float(f.get("t", i))
        r = st.step(img, t0 + t)
        if body.get("ledger"):
            alert_ids += _record(body.get("camera") or "演示序列", img, r, t0 + t, True, cfg)
        out.append(_slim(r, t, t0 + t))
    return {"frames": out, "alert_ids": alert_ids}


@app.post("/api/whitelist/check")
def whitelist_check(body: dict):
    ts = _start({"start": body.get("when")})
    cfg = {**engine.DEFAULT_CFG, **(body.get("cfg") or {})}
    d = datetime.fromtimestamp(ts).date()
    code, hol = engine.day_kind(d, cfg)
    return {"active": engine.time_whitelist(ts, cfg), "day": "节假日" + (f"（{hol}）" if hol else "") if code == 8 else
            "周" + "一二三四五六日"[code - 1]}


@app.get("/api/evidence/{aid}")
def evidence(aid: int):
    a = next((x for x in db.list_alerts(10000, order_no="05") if x["id"] == aid), None)
    if not a or len(a["snapshots"]) < 2:
        raise HTTPException(404)
    p = db.SNAP / Path(a["snapshots"][1]).name
    return FileResponse(p, filename=f"saig05_evidence_{aid}.jpg")


def on_frame(name: str, img, ts: float):
    st = LIVE[name]
    with LOCK:
        r = st["state"].step(img, ts)
        _record(name, img, r, ts, False, st["state"].cfg)
        st["last"] = _slim(r, ts - st["t0"], ts)


@app.post("/api/sources")
def add_source(body: dict):
    name = (body.get("name") or "摄像头1").strip()[:40]
    url = str(body.get("url", "")).strip()
    if not url:
        raise HTTPException(400, "需要视频地址、摄像头编号或图片文件夹")
    cfg = {**engine.DEFAULT_CFG, **(body.get("cfg") or {})}
    LIVE[name] = {"state": engine.GatherState(cfg), "last": None, "t0": time.time()}
    REG.add(name, url, float(body.get("interval", 5)), on_frame)
    return {"ok": True}


@app.get("/api/sources")
def sources():
    out = []
    for info in REG.list():
        st = LIVE.get(info["name"], {})
        last = st.get("last")
        info["last"] = last
        if last and st.get("state"):
            s = st["state"]
            area = s.areas()[0]["name"]
            info["curve"] = s.curve(last["t"] + st["t0"], area)
        out.append(info)
    return out


@app.delete("/api/sources/{name}")
def del_source(name: str):
    REG.remove(name)
    LIVE.pop(name, None)
    return {"ok": True}


def _warm():
    def w():
        from PIL import Image
        engine.GatherState().step(Image.new("RGB", (1280, 720)), time.time())
    threading.Thread(target=w, daemon=True).start()

app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8005)
