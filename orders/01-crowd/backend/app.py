"""#01 大客流风险识别与预警 — local web app (http://127.0.0.1:8001/)."""
import json
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException  # noqa: E402
from saig import db, vision  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.stream import Registry  # noqa: E402
from saig.server import add_ops_routes, add_warmup, make_app, run  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
ROOT = HERE.parents[1]
app = make_app(HERE, "#01 大客流风险识别与预警")
add_ops_routes(app, "01")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"  # production: demo samples are refused
REG = Registry()
LIVE: dict[str, dict] = {}
LOCK = threading.Lock()


def on_frame(name: str, img, ts: float):
    st = LIVE[name]
    r = engine.analyze(img, st["cfg"])
    feet = [vision.foot(b[:4]) for b in r["boxes"]]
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


def _present(items: list[dict]) -> list[dict]:
    """只保留本机确实存在的样例图。

    ShanghaiTech 样例按许可不随仓库分发，要运行 make_samples.py 才会下载；
    没下载时不把它们列给页面，页面就不会去请求不存在的缩略图。
    """
    return [c for c in items if (SAMPLES / str(c.get("file", ""))).is_file()]


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8"))
    for key in ("coco", "extra"):
        m[key] = _present(m.get(key) or [])
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


@app.post("/api/validate")
def validate(body: dict):
    """页面每次改阈值、面积或画区域都先来这里校验：errors 为空才重新研判，否则把原因显示在设置旁边。"""
    return {"errors": engine.validate({**engine.DEFAULT_CFG, **body})}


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


add_warmup(app, engine.warmup)  # 启动时后台预热模型，/api/warm 报告进度


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8001)
