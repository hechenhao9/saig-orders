"""#06 管制刀具类物品识别 — http://127.0.0.1:8006/"""
import base64
import io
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
from PIL import Image  # noqa: E402
from saig import db  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
app = make_app(HERE, "#06 管制刀具类物品识别")
add_ops_routes(app, "06")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8"))
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


def _record(r: dict, camera: str, demo: bool) -> int | None:
    if not r["blade"]:
        return None
    snap = db.save_snapshot(Image.open(io.BytesIO(base64.b64decode(r["image"].split(",", 1)[1]))), "06")
    zoom = db.save_snapshot(Image.open(io.BytesIO(base64.b64decode(r["zoom"].split(",", 1)[1]))), "06zoom") if r["zoom"] else None
    return db.add_alert("06", "疑似持刀", camera or "未命名机位", 3, f"疑似手持刀具，置信度 {r['p'] * 100:.0f}%",
                        {"conf": r["p"], "why": r["why"], "box": r["box"], "note": r["note"]}, [snap] + ([zoom] if zoom else []),
                        demo=demo)


@app.post("/api/analyze")
def analyze(body: dict):
    if PRODUCTION and body.get("sample"):
        raise HTTPException(403, "生产模式下不使用演示图片")
    r = engine.analyze(load_image(body, SAMPLES), body.get("cfg") or {})
    if body.get("ledger"):
        r["alert"] = _record(r, body.get("camera", ""), bool(body.get("sample")))
    return r


@app.post("/api/batch")
def batch(body: dict):
    """Many images at once (samples or uploads) -> one row each + totals by expected answer if given."""
    out = []
    t0 = time.perf_counter()
    for it in body.get("items", [])[:200]:
        r = engine.analyze(load_image(it, SAMPLES), body.get("cfg") or {})
        out.append({"name": it.get("name") or it.get("sample"), "truth": it.get("truth"), "blade": r["blade"], "p": r["p"],
                    "ms": r["ms"], "why": r["why"], "zoom": r["zoom"], "image": r["image"] if body.get("full") else None})
    return {"rows": out, "s": round(time.perf_counter() - t0, 1)}


def _warm():
    threading.Thread(target=engine.warmup, daemon=True).start()

app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8006)
