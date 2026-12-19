"""#07 人与物跨摄像头轨迹溯源 — http://127.0.0.1:8007/"""
import csv
import io
import json
import os
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import Response  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from saig import db, vision  # noqa: E402
from saig.server import add_ops_routes, make_app, run  # noqa: E402

import store  # noqa: E402

app = make_app(HERE, "#07 人与物跨摄像头轨迹溯源")
add_ops_routes(app, "07")
S = store.Store(Path(os.environ["SAIG07_DIR"]) if os.environ.get("SAIG07_DIR") else store.ROOT_DIR)
JOBS: "queue.Queue[tuple]" = queue.Queue()
PROG = {"queued": 0, "done": 0, "dup": 0, "failed": 0, "ms": []}


def _worker():
    while True:
        data, name, cam, ts, src = JOBS.get()
        try:
            r = S.add(data, name, cam, ts, src)
            PROG["dup" if r["dup"] else "done"] += 1
            if not r["dup"]:
                PROG["ms"] = (PROG["ms"] + [r["ms"]])[-50:]
        except Exception as e:
            PROG["failed"] += 1
            print("导入失败", name, e)
        JOBS.task_done()


threading.Thread(target=_worker, daemon=True).start()


def _ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        raise HTTPException(400, "时间格式应为 YYYY-MM-DDTHH:MM")


def _exif_time(data: bytes):
    try:
        ex = Image.open(io.BytesIO(data)).getexif()
        s = ex.get_ifd(0x8769).get(36867) or ex.get(306)  # DateTimeOriginal / DateTime
        return datetime.strptime(str(s), "%Y:%m:%d %H:%M:%S").timestamp() if s else None
    except Exception:
        return None


def head_height(box) -> int:
    """Rows from the top of a person box that hold the head.

    A full-body box is about 2.5x taller than wide and the head is its top 18%. In a close-up or half-body box the
    head takes far more of the height, so the estimate follows the box width (head ≈ 0.75 x shoulder width), capped at 60%.
    """
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return int(min(0.6 * h, max(0.18 * h, 0.75 * w)))


def blur_head(img: Image.Image, box) -> Image.Image:
    """Shown crops have the head pixelated: the system never needs the face."""
    x1, y1, x2, y2 = [int(v) for v in box]
    h = head_height(box)
    if h > 2 and x2 - x1 > 2:
        r = img.crop((x1, y1, x2, y1 + h))
        k = max(8, r.width // 9)  # about 9 blocks across however large the close-up is
        r = r.resize((max(1, r.width // k), max(1, r.height // k))).resize(r.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(max(1.5, k / 5)))
        img.paste(r, (x1, y1))
    return img


@app.get("/api/stats")
def stats():
    ims = S.images()
    return {"images": len(ims), "targets": {k: int(len(v["id"])) for k, v in S.T.items()}, "cameras": S.cameras(),
            "progress": {**PROG, "pending": JOBS.qsize(),
                         "avg_ms": round(sum(PROG["ms"]) / len(PROG["ms"])) if PROG["ms"] else None}}


@app.get("/api/images")
def images(camera: str = ""):
    return S.images(camera)


@app.get("/api/image/{i}")
def image(i: int):
    d = S.image(i)
    if not d:
        raise HTTPException(404)
    d["time"] = datetime.fromtimestamp(d["ts"]).strftime("%Y-%m-%d %H:%M:%S")
    return d


@app.get("/img/{i}")
def img(i: int, thumb: int = 0):  # always pixelated: there is no way to fetch a face through the API
    d = S.image(i)
    if not d:
        raise HTTPException(404)
    im = Image.open(S.path(i)).convert("RGB")
    for t in d["targets"]:
        if t["kind"] == "人":
            im = blur_head(im, t["box"])
    if thumb:
        im.thumbnail((480, 480))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return Response(b.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})


@app.get("/crop/{tid}")
def crop(tid: int):
    t = S.target(tid)
    if not t:
        raise HTTPException(404)
    im = Image.open(S.path(t["image"])).convert("RGB")
    if t["kind"] == "人":
        im = blur_head(im, t["box"])
    x1, y1, x2, y2 = t["box"]
    m = 0.06 * max(x2 - x1, y2 - y1)
    c = im.crop((max(0, x1 - m), max(0, y1 - m), min(im.width, x2 + m), min(im.height, y2 + m)))
    c.thumbnail((240, 320))
    b = io.BytesIO()
    c.save(b, "JPEG", quality=88)
    return Response(b.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})


@app.post("/api/import")
async def import_images(files: list[UploadFile] = File(...), camera: str = Form("A1 地铁B口闸机"), start: str = Form(""),
                        interval_s: float = Form(5)):
    t0 = _ts(start) or time.time()
    n = 0
    for i, f in enumerate(files):
        data = await f.read()
        if len(data) > 25 * 1024 * 1024:
            continue
        ts = _exif_time(data)
        JOBS.put((data, Path(f.filename or f"img{i}.jpg").name, camera.strip() or "未命名机位", ts or t0 + i * interval_s, "导入"))
        n += 1
    PROG["queued"] += n
    return {"queued": n}


def _query(body: dict) -> dict:
    if body.get("target"):
        t = S.target(int(body["target"]))
        if not t:
            raise HTTPException(404, "目标不存在")
        return {**t, "target": int(body["target"])}
    raise HTTPException(400, "请在图片上点选一个人或物品")


@app.post("/api/search")
def search(body: dict):
    q = _query(body)
    r = S.search(q, int(body.get("per_cam", 3)), float(body.get("threshold", 0.55)), set(body.get("exclude", [])),
                 _ts(body.get("from")), _ts(body.get("to")), [int(x) for x in body.get("confirmed", [])])
    for lst in r["cameras"].values():
        for x in lst:
            x["time"] = datetime.fromtimestamp(x["ts"]).strftime("%H:%M:%S")
    for x in r["trajectory"]:
        x["time"] = datetime.fromtimestamp(x["ts"]).strftime("%H:%M:%S")
    r["query"] = {"kind": q["kind"], "camera": q["camera"], "image": q["image"], "target": q.get("target"),
                  "time": datetime.fromtimestamp(q["ts"]).strftime("%H:%M:%S")}
    return r


@app.post("/api/cameras/{name}")
def put_camera(name: str, body: dict):
    S.move_camera(name, float(body["x"]), float(body["y"]))
    return {"ok": True}


def _route_png(traj: list[dict], cams: list[dict]) -> bytes:
    """Floor-plan picture of the route with numbered stops and head-blurred thumbnails."""
    W, H = 1000, 640
    im = Image.new("RGB", (W, H + 200), (246, 248, 251))
    d = ImageDraw.Draw(im)
    f, fb = vision.font(16), vision.font(20)
    for x in range(0, W, 40):
        d.line([(x, 0), (x, H)], fill=(232, 236, 242))
    for y in range(0, H, 40):
        d.line([(0, y), (W, y)], fill=(232, 236, 242))
    pos = {c["name"]: (c["x"], c["y"]) for c in cams}
    for c in cams:
        x, y = c["x"], c["y"]
        d.ellipse([x - 10, y - 10, x + 10, y + 10], fill=(156, 163, 175))
        d.text((x + 14, y - 10), c["name"], font=f, fill=(55, 65, 81))
    pts = [pos[s["camera"]] for s in traj if s["camera"] in pos]
    for a, b in zip(pts, pts[1:]):
        d.line([a, b], fill=(37, 99, 235), width=5)
    for k, s in enumerate(traj, 1):
        if s["camera"] not in pos:
            continue
        x, y = pos[s["camera"]]
        d.ellipse([x - 16, y - 16, x + 16, y + 16], fill=(220, 38, 38) if k == 1 else (37, 99, 235))
        d.text((x - 6, y - 12), str(k), font=fb, fill=(255, 255, 255))
        d.text((x + 14, y + 10), datetime.fromtimestamp(s["ts"]).strftime("%H:%M:%S"), font=f, fill=(17, 24, 39))
    x0 = 10
    for k, s in enumerate(traj[:8], 1):
        try:
            t = S.target(s["target"]) if s.get("target") else None
            if not t:
                continue
            c = Image.open(S.path(t["image"])).convert("RGB")
            if t["kind"] == "人":
                c = blur_head(c, t["box"])
            c = c.crop([int(v) for v in t["box"]])
            c.thumbnail((110, 150))
            im.paste(c, (x0, H + 10))
            d.text((x0, H + 165), f"{k}. {datetime.fromtimestamp(s['ts']).strftime('%H:%M:%S')}", font=f, fill=(17, 24, 39))
            x0 += 122
        except Exception:
            pass
    d.text((W - 360, H - 26), "辅助研判，需人工复核 · 只比对外观，不识别人脸", font=f, fill=(107, 114, 128))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


@app.post("/api/export")
def export(body: dict):
    """ZIP: 轨迹.csv + 轨迹图.png (+ each stop's snapshot, heads pixelated)."""
    import zipfile
    traj = body.get("trajectory") or []
    if not traj:
        raise HTTPException(400, "还没有轨迹")
    buf, lines = io.BytesIO(), io.StringIO()
    w = csv.writer(lines)
    w.writerow(["序号", "时间", "机位", "相似度", "该机位连续出现(次)", "图片", "说明"])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, s in enumerate(traj, 1):
            t = datetime.fromtimestamp(s["ts"])
            fn = f"{k:02d}_{t.strftime('%H%M%S')}_{s['camera']}.jpg".replace("/", "_").replace(" ", "")
            w.writerow([k, t.strftime("%Y-%m-%d %H:%M:%S"), s["camera"], s.get("sim"), s.get("n", 1), fn,
                        "起点（查询图）" if s.get("query") else ("已人工确认" if s.get("confirmed") else "待复核")])
            if s.get("image"):
                z.writestr(fn, img(int(s["image"])).body)
        z.writestr("轨迹.csv", "\ufeff" + lines.getvalue())
        z.writestr("轨迹图.png", _route_png(traj, S.cameras()))
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename=trace_{time.strftime('%Y%m%d-%H%M%S')}.zip"})


@app.post("/api/route.png")
def route_png(body: dict):
    return Response(_route_png(body.get("trajectory") or [], S.cameras()), media_type="image/png")


@app.post("/api/push")
def push(body: dict):
    traj = body.get("trajectory") or []
    if not traj:
        raise HTTPException(400, "还没有轨迹")
    from io import BytesIO
    snap = db.save_snapshot(Image.open(BytesIO(_route_png(traj, S.cameras()))), "07")
    route = " → ".join(f"{s['camera']} {datetime.fromtimestamp(s['ts']).strftime('%H:%M')}" for s in traj)
    aid = db.add_alert("07", "跨摄像头轨迹", traj[0]["camera"], 1, f"轨迹溯源 {len(traj)} 个点位：{route}"[:200],
                       {"note": "外观比对结果仅为辅助研判，需人工复核；不识别人脸", "stops": len(traj)}, [snap])
    return {"ok": True, "alert": aid}


@app.post("/api/samples")
def samples():
    man = json.loads((HERE / "samples" / "gallery.json").read_text("utf-8"))
    day0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    for it in man:
        JOBS.put(((HERE / "samples" / "gallery" / it["file"]).read_bytes(), it["file"], it["camera"], day0 + it["t"], "样例"))
    PROG["queued"] += len(man)
    return {"queued": len(man)}


@app.post("/api/clear")
def clear():
    S.clear()
    return {"ok": True}


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else 8007)
