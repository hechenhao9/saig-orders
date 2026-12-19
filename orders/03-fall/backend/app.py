"""#03 晕倒、跌倒识别 — local web app (http://127.0.0.1:8003/)."""
import io
import json
import os
import sys
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException  # noqa: E402
from fastapi.responses import Response  # noqa: E402
from saig import db  # noqa: E402
from saig.io import load_image  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402
from saig.stream import Registry  # noqa: E402

import engine  # noqa: E402

SAMPLES = HERE / "samples"
app = make_app(HERE, "#03 晕倒、跌倒识别")
add_ops_routes(app, "03")
PRODUCTION = os.environ.get("SAIG_PRODUCTION") == "1"
REG = Registry()
LIVE: dict[str, dict] = {}
LOCK = threading.Lock()


def _record(camera: str, r: dict, ts: float, demo: bool) -> list[int]:
    ids = []
    for a in r["alerts"]:
        snap = db.save_snapshot(r["snapshot"], "03")  # heads are already blurred in the snapshot
        x1, y1, x2, y2 = a["box"]
        where = (a["zone"] + "，" if a["zone"] else "") + f"画面位置 ({(x1 + x2) / 2:.0f}, {y2:.0f})"
        ids.append(db.add_alert("03", "疑似倒地", camera, 3,
                                f"疑似有人倒地，已持续 {a['down_s']:.0f} 秒（{where}）",
                                {"down_s": a["down_s"], "zone": a["zone"], "box": a["box"], "p_down": a["p_down"],
                                 "fell_at": a["since"], "why": a["why"]}, [snap], demo=demo, ts=ts))
    return ids


def on_frame(name: str, img, ts: float):
    st = LIVE[name]
    with LOCK:
        r = st["watch"].step(img, ts - st["t0"])
        _record(name, r, ts, demo=False)
        st["last"] = {k: r[k] for k in ("n_down", "ms", "image")}
        st["last"]["people"] = [{k: p.get(k) for k in ("p_down", "down", "posture", "down_s")} for p in r["people"]]
        st["last"]["ts"] = ts


@app.get("/api/manifest")
def manifest():
    m = json.loads((SAMPLES / "manifest.json").read_text("utf-8"))
    ev = HERE / "eval_results.json"
    m["eval"] = json.loads(ev.read_text("utf-8")) if ev.exists() else None
    m["defaults"] = engine.DEFAULT_CFG
    m["production"] = PRODUCTION
    return m


def _public(r: dict) -> dict:
    r = dict(r)
    r.pop("snapshot", None)
    r["people"] = [{k: v for k, v in p.items() if k != "kpts"} for p in r["people"]]
    return r


@app.post("/api/analyze")
def analyze(body: dict):
    if PRODUCTION and body.get("sample"):
        raise HTTPException(403, "生产模式下不使用演示图片")
    return _public(engine.analyze(load_image(body, SAMPLES), body.get("cfg") or {}))


@app.post("/api/sequence")
def sequence(body: dict):
    if PRODUCTION and any(f.get("sample") for f in body.get("frames", [])):
        raise HTTPException(403, "生产模式下不使用演示图片")
    w = engine.Watch(body.get("cfg") or {})
    out = []
    t0 = time.time()
    for i, f in enumerate(body.get("frames", [])[:600]):
        t = float(f.get("t", i))
        r = w.step(load_image(f, SAMPLES), t)
        if body.get("ledger"):
            _record(body.get("camera") or "演示序列", r, t0 + t, demo=True)
        p = _public(r)
        out.append({"t": t, "image": p["image"], "ms": p["ms"], "n_down": p["n_down"],
                    "people": [{k: q.get(k) for k in ("p_down", "down", "posture", "down_s", "why")} for q in p["people"]],
                    "alerts": [{k: a[k] for k in ("down_s", "zone", "p_down", "why")} for a in r["alerts"]]})
    return {"frames": out}


@app.post("/api/sources")
def add_source(body: dict):
    name = (body.get("name") or "摄像头1").strip()[:40]
    url = str(body.get("url", "")).strip()
    if not url:
        raise HTTPException(400, "需要视频地址、摄像头编号或图片文件夹")
    LIVE[name] = {"watch": engine.Watch(body.get("cfg") or {}), "last": None, "t0": time.time()}
    REG.add(name, url, float(body.get("interval", 1)), on_frame)
    return {"ok": True}


@app.get("/api/sources")
def sources():
    return [dict(info, last=LIVE.get(info["name"], {}).get("last")) for info in REG.list()]


@app.delete("/api/sources/{name}")
def del_source(name: str):
    REG.remove(name)
    LIVE.pop(name, None)
    return {"ok": True}


@app.get("/api/alerts/{aid}/evidence.zip")
def evidence(aid: int):
    """Evidence pack for one alert: snapshot (heads blurred), alert card (txt) and raw record (json)."""
    a = next((x for x in db.list_alerts(10000, order_no="03") if x["id"] == aid), None)
    if not a:
        raise HTTPException(404)
    buf = io.BytesIO()
    fmt = lambda ts: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""  # noqa: E731
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in a["snapshots"]:
            p = db.SNAP / s
            if p.exists():
                z.write(p, f"截图_{s}")
        card = (f"提示编号：{a['id']}\n时间：{fmt(a['ts'])}\n机位：{a['camera']}\n内容：{a['title']}\n"
                f"判断依据：{a['detail'].get('why', '')}\n复核状态：{a['status']}（{a['reviewer'] or ''} {fmt(a['reviewed_ts'])}）\n"
                f"备注：{a['note'] or ''}\n\n说明：系统只判断姿态，不做人脸识别，截图中头部已打码。本提示需人工到场或调看画面确认。\n")
        z.writestr("提示卡.txt", card)
        z.writestr("记录.json", json.dumps(a, ensure_ascii=False, indent=1))
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename=saig03_alert_{aid}.zip"})


def _warm():
    threading.Thread(target=engine.warmup, daemon=True).start()

app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8003)
