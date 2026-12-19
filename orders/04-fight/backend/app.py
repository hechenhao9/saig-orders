"""#04 打架斗殴（激烈肢体冲突）识别 — http://127.0.0.1:8004/

Single stills, batches, or a series of stills from one camera (time order). On a series, two consecutive stills above
the threshold raise one prompt with 5 stills before and 5 after (heads pixelated) — written to the shared review
ledger (data/saig.db) for the #10 board. Nothing is decided automatically.
"""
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
from saig import db, vision  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
app = make_app(HERE, "#04 打架斗殴识别")
add_ops_routes(app, "04")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8")) if (SAMPLES / "manifest.json").exists() else {"images": [], "sequences": []}
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


def _img(it: dict):
    if PRODUCTION and it.get("sample"):
        raise HTTPException(403, "生产模式下不使用演示图片")
    return load_image(it, SAMPLES)


@app.post("/api/analyze")
def analyze(body: dict):
    return engine.analyze_still(_img(body), body.get("cfg") or {})


@app.post("/api/batch")
def batch(body: dict):
    out, t0 = [], time.perf_counter()
    for it in body.get("items", [])[:200]:
        r = engine.analyze_still(_img(it), body.get("cfg") or {})
        out.append({"name": it.get("name") or it.get("sample"), "truth": it.get("truth"), "conflict": r["conflict"],
                    "p": r["p_conflict"], "why": r["why"], "ms": r["ms"]})
    return {"rows": out, "s": round(time.perf_counter() - t0, 1)}


@app.post("/api/sequence")
def sequence(body: dict):
    """A series of stills from one camera, in time order: per-still probability + prompts with 5 before / 5 after."""
    cfg = body.get("cfg") or {}
    camera = (body.get("camera") or "步行街中段").strip()
    w = engine.Watch(cfg)
    t0 = float(body.get("t0") or time.time())
    steps, packs = [], []
    items = body.get("items", [])[:120]
    for k, it in enumerate(items):
        t = t0 + float(it.get("dt", k * float(body.get("interval_s", 2))))
        r = w.step(_img(it), t)
        steps.append({"i": k, "t": round(t - t0, 1), "p": r["p_conflict"], "why": r["why"], "alert": bool(r["alerts"]), "ms": r["ms"]})
        packs += r["evidence_ready"]
    packs += w.flush()
    alerts = []
    for ev in packs:
        rel = dict(ev, t=ev["t"] - t0)
        strip = engine.evidence_strip({**rel, "before": [(a - t0, b) for a, b in ev["before"]], "at": (ev["t"] - t0, ev["at"][1]),
                                       "after": [(a - t0, b) for a, b in ev["after"]]}, blur=True, camera=camera)
        aid = None
        if body.get("ledger", True):
            snap = db.save_snapshot(engine.blur_heads(ev["at"][1]), "04")
            path = db.save_snapshot(strip, "04strip")
            aid = db.add_alert("04", "疑似打架斗殴", camera, 3, f"疑似激烈肢体冲突，可能性 {ev['p'] * 100:.0f}%",
                               {"p": ev["p"], "why": ev["why"], "before": len(ev["before"]), "after": len(ev["after"]),
                                "note": "连续两张超过阈值才提示；前后各 5 张抓拍见证据条；头部已打码；须人工复核"},
                               [snap, path], demo=any(i.get("sample") for i in items), ts=ev["t"])
        alerts.append({"t": round(ev["t"] - t0, 1), "p": ev["p"], "why": ev["why"], "before": len(ev["before"]),
                       "after": len(ev["after"]), "strip": vision.to_data_url(strip), "alert": aid,
                       "time": datetime.fromtimestamp(ev["t"]).strftime("%H:%M:%S")})
    return {"steps": steps, "alerts": alerts, "camera": camera}


def _warm():
    threading.Thread(target=engine.warmup, daemon=True).start()


app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8004)
