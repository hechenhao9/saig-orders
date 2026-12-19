"""#09 用一句话查抓拍图片 — http://127.0.0.1:8009/"""
import csv
import io
import os
import queue
import sys
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, Response  # noqa: E402
from PIL import Image  # noqa: E402
from saig import db  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402

import gallery  # noqa: E402

app = make_app(HERE, "#09 用一句话查抓拍图片")
from saig import llm  # noqa: E402

llm.install(app, "09")  # 可选：只把问句文字发给大模型帮忙理解，图片不出本机；未配置时完全离线
add_ops_routes(app, "09")
G = gallery.Gallery(Path(os.environ["SAIG09_DIR"]) if os.environ.get("SAIG09_DIR") else gallery.ROOT_DIR)
JOBS: "queue.Queue[tuple]" = queue.Queue()
PROG = {"queued": 0, "done": 0, "dup": 0, "failed": 0, "last": "", "ms": []}


def _worker():
    while True:
        data, name, cam, ts, src = JOBS.get()
        try:
            r = G.add(data, name, cam, ts, src)
            PROG["dup" if r["dup"] else "done"] += 1
            if not r["dup"]:
                PROG["ms"] = (PROG["ms"] + [r["ms"]])[-50:]
            PROG["last"] = name
        except Exception as e:  # a broken file must not stop the queue
            PROG["failed"] += 1
            PROG["last"] = f"{name}：{e}"
        JOBS.task_done()


threading.Thread(target=_worker, daemon=True).start()


def _ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        raise HTTPException(400, "时间格式应为 YYYY-MM-DDTHH:MM")


@app.get("/api/stats")
def stats():
    ts = [m["ts"] for m in G.meta.values()]
    return {"images": len(G), "cameras": G.cameras(), "from": min(ts) if ts else None, "to": max(ts) if ts else None,
            "progress": {**PROG, "pending": JOBS.qsize(), "avg_ms": round(sum(PROG["ms"]) / len(PROG["ms"])) if PROG["ms"] else None}}


@app.post("/api/import")
async def import_images(files: list[UploadFile] = File(...), camera: str = Form("1号摄像头"), start: str = Form(""),
                        interval_s: float = Form(0)):
    """Queue uploaded images. Time/camera priority: metadata.csv row > file name (CAM-01_20261219_163021.jpg) >
    EXIF capture time > `start` + i*interval > now. A metadata.csv may be uploaded together with the pictures."""
    t0 = _ts(start)
    n = 0
    meta = {}
    datas = []
    for f in files:
        data = await f.read()
        if (f.filename or "").lower().endswith(".csv"):
            meta.update(gallery.read_metadata_csv(data.decode("utf-8-sig", "replace")))
        else:
            datas.append((f, data))
    for i, (f, data) in enumerate(datas):
        if len(data) > 25 * 1024 * 1024:
            continue
        ts = None
        try:
            ex = gallery.exif_time(Image.open(io.BytesIO(data)))
        except Exception:
            PROG["failed"] += 1
            continue
        name = Path(f.filename or f"img{i}.jpg").name
        n_cam, n_ts = gallery.name_meta(name)
        m = meta.get(name, {})
        ts = m.get("ts") or n_ts or ex or (t0 + i * interval_s if t0 else None)
        cam = m.get("camera") or n_cam or camera.strip() or "未命名摄像头"
        JOBS.put((data, name, cam, ts, "导入"))
        n += 1
    PROG["queued"] += n
    return {"queued": n}


@app.post("/api/search")
def search(body: dict):
    q = (body.get("q") or "").strip()
    if not q:
        raise HTTPException(400, "请输入一句描述")
    r = G.search(q, int(body.get("top", 20)), body.get("camera", ""), _ts(body.get("from")), _ts(body.get("to")),
                 body.get("parse", True), bool(body.get("ai")))
    for x in r["results"]:
        row = G.row(x["id"])
        x["name"], x["w"], x["h"] = row["name"], row["w"], row["h"]
        x["time"] = datetime.fromtimestamp(x["ts"]).strftime("%Y-%m-%d %H:%M:%S")
    return r


@app.get("/img/{i}")
def img(i: int, thumb: int = 0):
    p = G.path(i)
    if not p or not p.exists():
        raise HTTPException(404)
    if thumb:
        im = Image.open(p)
        im.thumbnail((480, 480))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=82)
        return Response(b.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})
    return FileResponse(p)


@app.get("/api/image/{i}")
def image_info(i: int):
    row = G.row(i)
    if not row:
        raise HTTPException(404)
    objs = G.meta[i]["objects"]
    from engine import top_colors
    out = []
    for o in objs:
        d = {"kind": o["kind"], "box": o["box"], "conf": o["conf"]}
        if o["kind"] == "人":
            d["upper"], d["lower"] = top_colors(o["upper"]), top_colors(o["lower"])
            d["bags"] = [{"type": b["type"], "color": top_colors(b["hist"], 1)} for b in o["bags"]]
        else:
            d["color"] = top_colors(o.get("body") or [], 1)
        out.append(d)
    row["objects"] = out
    row["time"] = datetime.fromtimestamp(row["ts"]).strftime("%Y-%m-%d %H:%M:%S")
    return row


@app.delete("/api/image/{i}")
def delete(i: int):
    G.delete(i)
    return {"ok": True}


@app.post("/api/export")
def export(body: dict):
    """ZIP: the chosen original images (re-encoded, no EXIF) + 清单.csv (query, time, camera, score)."""
    ids = [int(i) for i in body.get("ids", [])][:500]
    if not ids:
        raise HTTPException(400, "请先勾选图片")
    scores = {int(k): v for k, v in (body.get("scores") or {}).items()}
    buf = io.BytesIO()
    lines = io.StringIO()
    w = csv.writer(lines)
    w.writerow(["序号", "文件", "抓拍时间", "摄像头", "匹配分", "查询描述", "说明"])
    meta = io.StringIO()
    mw = csv.writer(meta)
    mw.writerow(["file", "camera", "time"])  # same format the importer reads back
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, i in enumerate(ids, 1):
            row = G.row(i)
            if not row:
                continue
            t = datetime.fromtimestamp(row["ts"])
            fn = f"{k:02d}_{t.strftime('%Y%m%d-%H%M%S')}_{row['camera']}.jpg".replace("/", "_")
            z.write(G.path(i), fn)
            w.writerow([k, fn, t.strftime("%Y-%m-%d %H:%M:%S"), row["camera"], scores.get(i, ""), body.get("q", ""),
                        "检索结果仅为辅助提示，需人工复核"])
            mw.writerow([fn, row["camera"], t.strftime("%Y-%m-%d %H:%M:%S")])
        z.writestr("清单.csv", "\ufeff" + lines.getvalue())
        z.writestr("metadata.csv", "\ufeff" + meta.getvalue())
    name = f"search_{time.strftime('%Y%m%d-%H%M%S')}.zip"
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f"attachment; filename={name}"})


@app.post("/api/push")
def push(body: dict):
    """Send chosen hits to the duty board (#10) as one prompt for human review."""
    ids = [int(i) for i in body.get("ids", [])][:12]
    if not ids:
        raise HTTPException(400, "请先勾选图片")
    snaps = []
    for i in ids[:4]:
        im = Image.open(G.path(i))
        im.thumbnail((960, 960))
        snaps.append(db.save_snapshot(im, "09"))
    rows = [G.row(i) for i in ids]
    cam = rows[0]["camera"]
    aid = db.add_alert("09", "以文搜图", cam, 1, f"一句话查图：“{body.get('q', '')}” 命中 {len(ids)} 张，请复核",
                       {"note": "检索结果仅为辅助提示，需人工复核", "images": [r["name"] for r in rows],
                        "times": [datetime.fromtimestamp(r["ts"]).strftime("%m-%d %H:%M") for r in rows]}, snaps)
    return {"ok": True, "alert": aid}


@app.post("/api/samples")
def load_samples():
    """(Re)load the bundled demo gallery from samples/gallery (AI-generated + COCO; see README)."""
    import json
    man = json.loads((HERE / "samples" / "gallery.json").read_text("utf-8"))
    n = 0
    for it in man:
        p = HERE / "samples" / "gallery" / it["file"]
        JOBS.put((p.read_bytes(), it["file"], it["camera"], it["ts_today"] + _today0(), "样例"))
        n += 1
    PROG["queued"] += n
    return {"queued": n}


def _today0() -> float:
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _warm():
    def w():
        try:
            G.search("穿红色外套的人", 1)
        except Exception:
            pass
    threading.Thread(target=w, daemon=True).start()

app.router.on_startup.append(_warm)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8009)
