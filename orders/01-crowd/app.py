"""#01 大客流风险识别与预警 — local web app (http://127.0.0.1:8001/)."""
import json
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

from fastapi import HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from saig import db, vision  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.stream import Registry  # noqa: E402
from saig.server import make_app, run  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
ROOT = HERE.parents[1]
app = make_app(HERE, "#01 大客流风险识别与预警")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"  # production: demo samples are refused
REG = Registry()
LIVE: dict[str, dict] = {}
LOCK = threading.Lock()


def on_frame(name: str, img, ts: float):
    st = LIVE[name]
    r = engine.analyze(img, st["cfg"])
    feet = [vision.foot(b[:4]) for b in r["boxes"]]
    line = st["cfg"].get("line") or []
    with LOCK:
        tracked = st["tracker"].update(feet)
        if st["lc"]:
            st["lc"].update(tracked)
            st["entered"], st["left"] = st["lc"].entered, st["lc"].left
        t_min = (ts - st["t0"]) / 60
        st["series"].append((round(t_min, 2), r["in_zone_exact"]))
        st["series"] = st["series"][-240:]
        st["last"] = {k: r[k] for k in ("total", "in_zone", "density", "level", "level_name", "ms", "image", "mode_name")}
        st["last"]["ts"] = ts
        ths = engine.count_thresholds(st["cfg"])
        trend = engine.forecast(st["series"], 10.0, thresholds_count=ths)
        if trend:
            trend["level"] = engine.level_of(trend["value"], ths)
            trend["level_name"] = engine.LEVELS[trend["level"]][1]
        st["trend"] = trend
        lv = r["level"]
        due = lv > st["alert_level"] or (lv > 0 and ts - st["alert_ts"] > 300)
        if lv > 0 and due:
            snap = db.save_snapshot(img, "01")
            db.add_alert("01", "大客流", name, lv, f"{r['level_name']}：区域内 {r['in_zone']} 人",
                         {"density": r["density"], "in_zone": r["in_zone"], "trend": trend}, [snap], ts=ts)
            st["alert_ts"] = ts
        st["alert_level"] = lv


@app.post("/api/sources")
def add_source(body: dict):
    name = (body.get("name") or "摄像头1").strip()[:40]
    url = str(body.get("url", "")).strip()
    if not url:
        raise HTTPException(400, "需要视频地址、摄像头编号或图片文件夹")
    cfg = {**engine.DEFAULT_CFG, **(body.get("cfg") or {})}
    errs = engine.validate(cfg)
    if errs:
        raise HTTPException(400, "；".join(errs))
    LIVE[name] = {"cfg": cfg, "tracker": vision.CentroidTracker(float(cfg.get("track_px", 160))), "series": [],
                  "lc": vision.LineCounter(cfg["line"]) if len(cfg.get("line") or []) == 2 else None, "entered": 0, "left": 0, "last": None, "trend": None, "t0": time.time(),
                  "alert_level": 0, "alert_ts": 0}
    REG.add(name, url, float(body.get("interval", 2)), on_frame)
    return {"ok": True}


@app.get("/api/sources")
def sources():
    out = []
    for info in REG.list():
        st = LIVE.get(info["name"], {})
        info.update({"entered": st.get("entered"), "left": st.get("left"), "trend": st.get("trend"),
                     "series": st.get("series", [])[-60:], "last": st.get("last")})
        out.append(info)
    return out


@app.delete("/api/sources/{name}")
def del_source(name: str):
    REG.remove(name)
    LIVE.pop(name, None)
    return {"ok": True}


@app.get("/health")
def health():
    sys.path.insert(0, str(ROOT / "tools"))
    from check_models import check  # noqa: PLC0415

    problems = check()
    return {"ok": not problems, "order": "01", "production": PRODUCTION, "sources": REG.list(),
            "models_ok": not problems, "model_problems": problems}


@app.get("/api/alerts.csv")
def alerts_csv():
    import csv
    import io

    from fastapi.responses import Response
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["编号", "时间", "摄像头", "等级", "内容", "复核状态", "复核人", "复核时间", "备注"])
    for a in db.list_alerts(10000, order_no="01"):
        w.writerow([a["id"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(a["ts"])), a["camera"], a["level"],
                    a["title"], a["status"], a["reviewer"],
                    time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(a["reviewed_ts"])) if a["reviewed_ts"] else "",
                    a["note"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=saig01_alerts.csv"})


@app.post("/api/validate")
def validate(body: dict):
    return {"errors": engine.validate({**engine.DEFAULT_CFG, **body})}


@app.get("/api/alerts")
def alerts():
    return db.list_alerts(50, order_no="01")


@app.post("/api/alerts/{aid}")
def review(aid: int, body: dict):
    db.review(aid, body.get("status", "确认"), body.get("note", ""))
    return {"ok": True}


@app.get("/snap/{name}")
def snap(name: str):
    p = db.SNAP / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8"))
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


@app.post("/api/analyze")
def analyze(body: dict):
    if PRODUCTION and body.get("sample"):
        raise HTTPException(403, "生产模式下不使用演示图片")
    img = load_image(body, SAMPLES)
    return engine.analyze(img, body.get("cfg") or {})


@app.post("/api/sequence")
def sequence(body: dict):
    frames = [(load_image(f, SAMPLES), float(f.get("t", i))) for i, f in enumerate(body.get("frames", []))]
    return engine.sequence(frames, body.get("cfg") or {})


@app.on_event("startup")
def _warm():
    threading.Thread(target=engine.warmup, daemon=True).start()


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8001)
