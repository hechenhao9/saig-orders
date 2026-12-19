"""#02 车流统计与机动车、非机动车穿行 — local web app (http://127.0.0.1:8002/)."""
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
from saig import db  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402
from saig.stream import Registry  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
app = make_app(HERE, "#02 车流统计与机动车、非机动车穿行")
add_ops_routes(app, "02")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"
REG = Registry()
LIVE: dict[str, dict] = {}
LOCK = threading.Lock()


def _record(camera: str, img, r: dict, ts: float, demo: bool) -> list[int]:
    """Write each confirmed event to the shared alert ledger with a snapshot."""
    ids = []
    for e in r["confirmed_events"]:
        snap = db.save_snapshot(img, "02")
        what = f"{e['kind']}：{e['cls3']}" + (f"（{e['zone']}）" if e.get("zone") else "") + \
            (f"，约 {e['kmh']} km/h，周边 {e['nearby_people']} 人" if e.get("kmh") else "")
        ids.append(db.add_alert("02", e["kind"], camera, 2, what,
                                {k: e.get(k) for k in ("zone", "cls3", "box", "kmh", "nearby_people")},
                                [snap], demo=demo, ts=ts))
    return ids


def on_frame(name: str, img, ts: float):
    st = LIVE[name]
    with LOCK:
        r = st["state"].step(img, ts)
        _record(name, img, r, ts, demo=False)
        st["last"] = {k: r[k] for k in ("counts", "flow", "unique", "ms", "image")}
        st["last"]["events"] = [{k: e.get(k) for k in ("kind", "zone", "cls3", "kmh")} for e in r["events"]]
        st["last"]["ts"] = ts
        st["series"].append([round((ts - st["t0"]) / 60, 2), r["counts"]["机动车"], r["counts"]["非机动车"],
                             r["counts"]["行人"] + r["counts"]["骑行者"]])
        st["series"] = st["series"][-240:]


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
    """Run a list of frames ({sample|image, t}) through one camera state. ledger=true writes demo alerts."""
    if PRODUCTION and any(f.get("sample") for f in body.get("frames", [])):
        raise HTTPException(403, "生产模式下不使用演示图片")
    st = engine.SequenceState(body.get("cfg") or {})
    out = []
    t0 = time.time()
    for i, f in enumerate(body.get("frames", [])[:400]):
        img = load_image(f, SAMPLES)
        t = float(f.get("t", i))
        r = st.step(img, t)
        if body.get("ledger"):
            _record(body.get("camera") or "演示序列", img, r, t0 + t, demo=True)
        out.append({"t": t, "counts": r["counts"], "flow": r["flow"], "unique": r["unique"], "ms": r["ms"],
                    "image": r["image"],
                    "events": [{k: e.get(k) for k in ("kind", "zone", "cls3")} for e in r["events"]],
                    "confirmed": [{k: e.get(k) for k in ("kind", "zone", "cls3", "kmh", "nearby_people")}
                                  for e in r["confirmed_events"]],
                    "speeds": [o["kmh"] for o in r["objects"] if o.get("kmh") is not None]})
    return {"frames": out}


@app.post("/api/sources")
def add_source(body: dict):
    name = (body.get("name") or "摄像头1").strip()[:40]
    url = str(body.get("url", "")).strip()
    if not url:
        raise HTTPException(400, "需要视频地址、摄像头编号或图片文件夹")
    cfg = {**engine.DEFAULT_CFG, **(body.get("cfg") or {})}
    LIVE[name] = {"state": engine.SequenceState(cfg), "series": [], "last": None, "t0": time.time()}
    REG.add(name, url, float(body.get("interval", 1)), on_frame)
    return {"ok": True}


@app.get("/api/sources")
def sources():
    out = []
    for info in REG.list():
        st = LIVE.get(info["name"], {})
        info.update({"last": st.get("last"), "series": st.get("series", [])[-60:]})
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
        engine.analyze(Image.new("RGB", (1280, 720)))
    threading.Thread(target=w, daemon=True).start()

app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8002)
