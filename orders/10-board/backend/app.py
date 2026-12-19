"""#10 统一预警看板与人工复核闭环 — http://127.0.0.1:8010/   (python run.py 10 lan  → 手机扫码联动)."""
import asyncio
import base64
import io
import json
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, Response, StreamingResponse  # noqa: E402
from PIL import Image  # noqa: E402
from saig import db  # noqa: E402
from saig.server import make_app, run  # noqa: E402

import board  # noqa: E402

app = make_app(HERE, "#10 统一预警看板")
STATIC = HERE / "frontend"
REPORTS = db.DATA / "reports"
# Phones on the LAN need this code (shown on the desktop with the QR); requests from this computer don't.
PAIR = os.environ.get("SAIG_PAIR_CODE") or f"{secrets.randbelow(10 ** 6):06d}"
board.ensure_cameras()


def _local(req: Request) -> bool:
    return (req.client.host if req.client else "") in ("127.0.0.1", "::1", "testclient", "localhost")


def _guard(req: Request) -> str:
    if _local(req):
        return "电脑"
    if req.headers.get("x-pair") == PAIR or req.query_params.get("k") == PAIR:
        return "手机"
    raise HTTPException(403, "请扫描看板上的二维码，或输入六位联动码")


def _version() -> dict:
    c = db.conn()
    a = c.execute("SELECT COALESCE(MAX(id),0) FROM alerts").fetchone()[0]
    b = c.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
    return {"alerts": a, "audit": b}


def _lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the LAN interface
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


for page in ("m", "screen", "report"):
    def _page(page=page):
        return FileResponse(STATIC / f"{page}.html")
    app.add_api_route(f"/{page}", _page, methods=["GET"], include_in_schema=False)


@app.get("/api/state")
def state(req: Request, days: float = 1.0, order: str = "", status: str = "", camera: str = "", q: str = "",
          demo: int = 1):
    _guard(req)
    since = time.time() - days * 86400 if days > 0 else None
    rows = db.list_alerts(2000, order_no=order or None, status=status or None, since=since, include_demo=bool(demo))
    board.place_unknown_cameras(rows)
    cams = board.cameras()
    every = db.list_alerts(5000, since=since, include_demo=bool(demo))
    per = {c["name"]: {"total": 0, "pending": 0, "max_level": 0} for c in cams}
    for a in every:
        p = per.setdefault(a["camera"], {"total": 0, "pending": 0, "max_level": 0})
        p["total"] += 1
        if a["status"] == "待复核":
            p["pending"] += 1
            p["max_level"] = max(p["max_level"], a["level"])
    for c in cams:
        c.update(per.get(c["name"], {}))
    if camera:
        rows = [a for a in rows if a["camera"] == camera]
    if q:
        rows = [a for a in rows if q in a["title"] or q in a["camera"] or q in a["kind"]]
    counts = {s: sum(1 for a in every if a["status"] == s) for s in db.STATUSES}
    by_order = {}
    for a in every:
        by_order[a["order_no"]] = by_order.get(a["order_no"], 0) + 1
    return {"alerts": rows, "cameras": cams, "counts": counts, "by_order": by_order, "orders": board.ORDERS,
            "version": _version(), "now": time.time()}


@app.get("/api/alert/{aid}")
def alert(aid: int, req: Request):
    _guard(req)
    a = db.get_alert(aid)
    if not a:
        raise HTTPException(404)
    a["audit"] = db.audit_for(aid)
    a["next"] = sorted(board.TRANSITIONS.get(a["status"], []))
    return a


@app.post("/api/alert/{aid}/action")
def action(aid: int, body: dict, req: Request):
    dev = _guard(req)
    try:
        row = board.act(aid, body.get("to", ""), body.get("note", ""), body.get("actor", ""), dev)
    except KeyError:
        raise HTTPException(404)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "audit": row}


@app.post("/api/ingest")
def ingest(body: dict, req: Request):
    """Other systems push prompts here: {order_no, kind, camera, level, title, detail, image_b64, ts}."""
    _guard(req)
    if not body.get("title") or not body.get("camera"):
        raise HTTPException(400, "需要 title 和 camera")
    snaps = []
    if body.get("image_b64"):
        try:
            raw = base64.b64decode(body["image_b64"].split(",")[-1])
            img = Image.open(io.BytesIO(raw))
            img.load()
        except Exception:
            raise HTTPException(400, "图片无法解析")
        snaps.append(db.save_snapshot(img, "ext"))
    order = str(body.get("order_no") or "EXT")[:3]
    aid = db.add_alert(order, str(body.get("kind") or "外部提示")[:20], str(body["camera"])[:40],
                       int(body.get("level") or 2), str(body["title"])[:200], body.get("detail") or {}, snaps,
                       demo=bool(body.get("demo")), ts=body.get("ts"))
    return {"ok": True, "id": aid}


@app.post("/api/cameras/{name}")
def put_camera(name: str, body: dict, req: Request):
    if not _local(req):
        raise HTTPException(403, "点位只能在值班电脑上调整")
    board.move_camera(name, float(body["x"]), float(body["y"]), body.get("location"))
    return {"ok": True}


@app.get("/api/audit/verify")
def verify(req: Request):
    _guard(req)
    return db.verify_audit()


@app.get("/api/events")
async def events(req: Request):
    """Server-sent events: pushes a new version whenever an alert or a review lands (phone ↔ desktop)."""
    _guard(req)

    async def gen():
        last = None
        while True:
            if await req.is_disconnected():
                break
            v = _version()
            if v != last:
                last = v
                yield f"data: {json.dumps(v)}\n\n"
            else:
                yield ": ping\n\n"
            await asyncio.sleep(1.0)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/report")
def report(req: Request, date: str = ""):
    _guard(req)
    return board.report(date or None)


@app.get("/api/report.csv")
def report_csv(req: Request, date: str = ""):
    _guard(req)
    r = board.report_csv(date or None)
    d = board.day_range(date or None)[2]
    return Response(r, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=duty_{d}.csv"})


@app.get("/api/report.md")
def report_md(req: Request, date: str = ""):
    _guard(req)
    d = board.day_range(date or None)[2]
    return Response(board.report_md(date or None), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=duty_{d}.md"})


@app.get("/api/report.xlsx")
def report_xlsx(req: Request, date: str = ""):
    _guard(req)
    d = board.day_range(date or None)[2]
    return Response(board.report_xlsx(date or None),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=duty_{d}.xlsx"})


@app.get("/api/audit.json")
def audit_json(req: Request):
    """Full append-only log with hashes, for archiving or an outside check of the chain."""
    _guard(req)
    rows = [dict(r) for r in db.conn().execute("SELECT * FROM audit ORDER BY id")]
    body = json.dumps({"exported": time.strftime("%Y-%m-%d %H:%M:%S"), "verify": db.verify_audit(), "rows": rows},
                      ensure_ascii=False, indent=1)
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename=audit_{time.strftime('%Y%m%d-%H%M%S')}.json"})


@app.post("/api/manual")
async def manual(req: Request):
    """Duty officer registers a prompt by hand (phone call, patrol report): source, camera, level, text, optional photo."""
    dev = _guard(req)
    form = await req.form()
    title = str(form.get("title") or "").strip()
    camera = str(form.get("camera") or "").strip()
    actor = str(form.get("actor") or "").strip()
    if not title or not camera or not actor:
        raise HTTPException(400, "需要填写内容、点位和登记人")
    snaps = []
    f = form.get("image")
    if f is not None and hasattr(f, "read"):
        data = await f.read()
        if data:
            try:
                img = Image.open(io.BytesIO(data))
                img.load()
            except Exception:
                raise HTTPException(400, "图片无法解析")
            snaps.append(db.save_snapshot(img, "manual"))
    aid = db.add_alert("EXT", "人工登记", camera[:40], int(form.get("level") or 2), title[:200],
                       {"note": f"人工登记（来源：{str(form.get('source') or '值班电话')[:30]}）", "登记人": actor[:20], "设备": dev},
                       snaps)
    return {"ok": True, "id": aid}


@app.get("/api/link")
def link(req: Request):
    """QR for the phone page. Only meaningful when started with `lan` (listens on the Wi-Fi interface)."""
    if not _local(req):
        raise HTTPException(403)
    host = os.environ.get("SAIG_HOST", "127.0.0.1")
    port = req.url.port or 8010
    ip = _lan_ip() if host == "0.0.0.0" else "127.0.0.1"
    url = f"http://{ip}:{port}/m?k={PAIR}"
    import qrcode
    import qrcode.image.svg
    svg = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2).to_string().decode()
    return {"url": url, "code": PAIR, "lan": host == "0.0.0.0", "svg": svg}


@app.get("/snap/{name}")
def snap(name: str, req: Request):
    _guard(req)
    p = db.SNAP / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


def _auto_reports():
    """Write yesterday's and today's reports to data/reports/ on start, then refresh every 10 minutes."""
    while True:
        try:
            REPORTS.mkdir(parents=True, exist_ok=True)
            for back in (1, 0):
                d = time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400))
                (REPORTS / f"值班日报_{d}.md").write_text(board.report_md(d), "utf-8")
                (REPORTS / f"值班日报_{d}.csv").write_text(board.report_csv(d), "utf-8")
        except Exception as e:  # never let the report writer take the board down
            print("日报生成失败：", e)
        time.sleep(600)


def _start():
    threading.Thread(target=_auto_reports, daemon=True).start()
    print(f"手机联动码：{PAIR}")

app.router.on_startup.append(_start)  # FastAPI 启动钩子（后台预热，服务先就绪）


if __name__ == "__main__":
    args = sys.argv[1:]
    if "lan" in args:
        os.environ["SAIG_HOST"] = "0.0.0.0"
        args.remove("lan")
    run(app, int(args[0]) if args else 8010)
