"""#17 扫码点单：顾客手机点单页、后厨屏、菜单管理、桌码打印，以及店主后台首页的数据接口。"""
from __future__ import annotations

import asyncio
import io
import json
import os
import queue
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, Response, StreamingResponse  # noqa: E402

import o17_chat  # noqa: E402
from shop import db, demo  # noqa: E402
from shop.app import owner, owner_page, public_base  # noqa: E402

router = APIRouter()
STATIC = HERE / "frontend"
STATUSES = ["待制作", "制作中", "已出餐", "已取消"]
MAX_QTY = 30
_rate: dict[str, deque] = defaultdict(deque)


def _today0() -> float:
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


PHOTOS = db.DATA / "menu_photos"


def photo_url(iid: int) -> str:
    """店主给这道菜传过照片就返回地址（带修改时间，换图后手机不会用旧缓存）。"""
    f = PHOTOS / f"{iid}.jpg"
    return f"/m/photo/{iid}.jpg?v={int(f.stat().st_mtime)}" if f.exists() else ""


def public_menu() -> list[dict]:
    keep = ("id", "name", "category", "price", "unit", "descr", "spicy", "veg", "signature", "allergens", "sold_out",
            "sort", "aliases", "active")
    return [{**{k: m[k] for k in keep}, "photo": photo_url(m["id"])} for m in db.menu()]


def order_view(o: dict) -> dict:
    o = dict(o)
    o["token"] = db.sign(f"o:{o['id']}")
    ack = o.get("kitchen_ack_ts")
    o["wait_s"] = round(ack - (o["scan_ts"] or o["created_ts"]), 1) if ack else None  # 扫码→后厨（含挑菜）
    o["push_ms"] = round((ack - o["created_ts"]) * 1000) if ack else None  # 下单→后厨屏收到
    return o


def _push_order(o: dict, kind: str = "order") -> None:
    db.publish(kind, {"order": order_view(o)})


# ------------------------------------------------------------------ pages

@router.get("/m/")
@router.get("/m")
def phone_page():
    return FileResponse(STATIC / "order.html", headers={"Cache-Control": "no-store"})


@router.get("/admin/kitchen")
def kitchen_page(request: Request):
    return owner_page(request, STATIC / "kitchen.html")


@router.get("/admin/menu")
def menu_page(request: Request):
    return owner_page(request, STATIC / "menu.html")


@router.get("/admin/tables")
def tables_page(request: Request):
    return owner_page(request, STATIC / "tables.html")


# ------------------------------------------------------------------ customer API

@router.get("/api/m/menu")
def m_menu(t: str = ""):
    s = db.shop()
    tbl = db.q1("SELECT * FROM tables_ WHERE name=?", t)
    return {"shop": {k: s[k] for k in ("name", "slogan", "hours", "address")}, "table": tbl["name"] if tbl else "",
            "menu": public_menu(), "version": db.menu_version(), "server_ts": time.time()}


@router.post("/api/m/chat")
def m_chat(body: dict):
    menu = public_menu()
    q = str(body.get("q", ""))
    hist = body.get("history") if isinstance(body.get("history"), list) else None
    res = o17_chat.llm_answer(q, menu, db.shop(), hist)  # 大模型优先，输出经菜单校验
    if res is None:
        res = o17_chat.answer(q, menu, db.shop())
        res["by"] = "rule"
    return res


def _check_rate(ip: str) -> None:
    dq = _rate[ip]
    now = time.time()
    while dq and now - dq[0] > 60:
        dq.popleft()
    if len(dq) >= int(os.environ.get("SHOP_ORDER_RATE", "8")):
        raise HTTPException(429, "下单太频繁了，请稍等一分钟或找店员")
    dq.append(now)


def place_order(body: dict, source: str = "扫码", ip: str = "") -> dict:
    """Price is computed here from the current menu, never taken from the phone."""
    items = body.get("items") or []
    if not items:
        raise HTTPException(400, "购物车是空的")
    table = str(body.get("table") or "").strip()[:20]
    if not db.q1("SELECT 1 FROM tables_ WHERE name=?", table):
        raise HTTPException(400, "桌号不对，请重新扫桌上的二维码")
    mode = "打包" if body.get("mode") == "打包" else "堂食"
    menu = {m["id"]: m for m in db.menu(include_inactive=True)}
    changes, lines = [], []
    merged: dict[int, dict] = {}
    for it in items:
        try:
            iid, qty = int(it["id"]), int(it["qty"])
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "购物车数据不对")
        if qty <= 0:
            continue
        m = menu.get(iid)
        if not m or not m["active"]:
            changes.append({"id": iid, "name": it.get("name", "?"), "kind": "下架"})
            continue
        if m["sold_out"]:
            changes.append({"id": iid, "name": m["name"], "kind": "售罄"})
            continue
        seen = it.get("price")
        if seen is not None and int(seen) != m["price"]:
            changes.append({"id": iid, "name": m["name"], "kind": "改价", "old": int(seen), "new": m["price"]})
        if iid in merged:
            merged[iid]["qty"] += qty
        else:
            merged[iid] = {"m": m, "qty": qty}
    if changes:
        raise HTTPException(409, {"msg": "菜单刚刚有变化，请核对后再下单", "changes": changes,
                                  "menu": public_menu(), "version": db.menu_version()})
    if not merged:
        raise HTTPException(400, "购物车是空的")
    for v in merged.values():
        if v["qty"] > MAX_QTY:
            raise HTTPException(400, f"{v['m']['name']} 一次最多点 {MAX_QTY} 份，更多请找店员")
        lines.append({"id": v["m"]["id"], "name": v["m"]["name"], "price": v["m"]["price"], "qty": v["qty"]})
    total = sum(x["price"] * x["qty"] for x in lines)

    # member discount (coupons / points) comes from #21 when it is installed
    mem = db.member_by_token(str(body.get("member_token") or ""))
    if mem and mem["status"] != "会员":
        mem = None
    adj = {"discount": 0, "coupon_id": None, "points_used": 0, "lines": []}
    hook = db.HOOKS.get("price_adjust")
    if mem and hook and (body.get("coupon_code") or body.get("use_points")):
        try:
            adj.update(hook(mem, body.get("coupon_code") or "", int(body.get("use_points") or 0), total) or {})
        except ValueError as e:
            raise HTTPException(400, str(e))
    discount = max(0, min(int(adj.get("discount") or 0), total))
    now = time.time()
    scan_ts = body.get("scan_ts")
    try:
        scan_ts = float(scan_ts) if scan_ts else now
    except (TypeError, ValueError):
        scan_ts = now
    scan_ts = min(now, max(now - 3600, scan_ts))
    with db.LOCK:
        seq = db.q1("SELECT COUNT(*) n FROM orders WHERE created_ts>=? AND demo=0", _today0())["n"] + 1
        no = time.strftime("%m%d") + f"-{seq:03d}"
        c = db.conn()
        cur = c.execute("""INSERT INTO orders(no,table_name,mode,status,total,discount,pay,note,member_id,coupon_id,
                           points_used,paid,source,scan_ts,created_ts,demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,0)""",
                        (no, table, mode, "待制作", total, discount, total - discount,
                         str(body.get("note") or "")[:100], mem["id"] if mem else None, adj.get("coupon_id"),
                         int(adj.get("points_used") or 0), source, scan_ts, now))
        oid = cur.lastrowid
        c.executemany("INSERT INTO order_items VALUES(?,?,?,?,?)",
                      [(oid, x["id"], x["name"], x["price"], x["qty"]) for x in lines])
        c.commit()
    o = db.order_full(oid)
    _push_order(o, "new_order")
    errs = db.emit("order_created", o)
    out = order_view(db.order_full(oid))
    out["discount_lines"] = adj.get("lines") or []
    out["hook_errors"] = errs
    return out


@router.post("/api/m/order")
def m_order(body: dict, request: Request):
    _check_rate(request.client.host if request.client else "")
    return place_order(body, "扫码")


@router.get("/api/m/order/{oid}")
def m_order_get(oid: int, k: str = ""):
    if db.unsign(k) != f"o:{oid}":
        raise HTTPException(403, "订单链接不对")
    o = db.order_full(oid)
    if not o:
        raise HTTPException(404)
    return order_view(o)


async def _sse(request: Request, keep) -> StreamingResponse:
    qu = db.subscribe()

    async def gen():
        try:
            yield "retry: 2000\n\n"
            yield f"data: {json.dumps({'kind': 'hello', 'ts': time.time(), 'version': db.menu_version()})}\n\n"
            last = time.time()
            while True:
                # poll the thread-safe queue without tying up a worker thread per open phone
                try:
                    msg = qu.get_nowait()
                except queue.Empty:
                    if time.time() - last > 10:
                        if await request.is_disconnected():
                            break
                        last = time.time()
                        yield ": ping\n\n"
                    await asyncio.sleep(0.03)
                    continue
                msg = keep(msg)
                if msg:
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
        finally:
            db.unsubscribe(qu)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/api/m/stream")
async def m_stream(request: Request, orders: str = ""):
    """Phone stream: menu changes for everyone, status only for the phone's own orders."""
    mine = set()
    for part in orders.split(","):
        if "." in part:
            v = db.unsign(part)
            if v and v.startswith("o:"):
                mine.add(int(v[2:]))

    def keep(msg):
        if msg["kind"] == "menu":
            it = msg.get("item")
            return {**msg, "item": {**it, "photo": photo_url(it["id"])}} if it else msg
        if msg["kind"] in ("order", "new_order") and msg["order"]["id"] in mine:
            o = msg["order"]
            return {"kind": "order", "order": {k: o[k] for k in ("id", "no", "status", "wait_s")}}
        return None

    return await _sse(request, keep)


# ------------------------------------------------------------------ owner API: kitchen

@router.get("/api/admin/kitchen/stream", dependencies=[Depends(owner)])
async def kitchen_stream(request: Request):
    return await _sse(request, lambda msg: msg if msg["kind"] in ("new_order", "order", "menu") else None)


@router.get("/api/admin/orders", dependencies=[Depends(owner)])
def list_orders(scope: str = "today"):
    if scope == "active":
        rows = db.q("SELECT * FROM orders WHERE status IN ('待制作','制作中') ORDER BY created_ts")
    else:
        rows = db.q("SELECT * FROM orders WHERE created_ts>=? ORDER BY created_ts DESC LIMIT 300", _today0())
    out = []
    for o in rows:
        o["items"] = db.q("SELECT * FROM order_items WHERE order_id=?", o["id"])
        out.append(order_view(o))
    return out


@router.get("/api/admin/kitchen/stats", dependencies=[Depends(owner)])
def kitchen_stats():
    rows = db.q("""SELECT kitchen_ack_ts - scan_ts w, kitchen_ack_ts - created_ts p, done_ts - created_ts d FROM orders
                   WHERE created_ts>=? AND demo=0 AND kitchen_ack_ts IS NOT NULL""", _today0())
    ws = [r["w"] for r in rows if r["w"] is not None]
    ps = [r["p"] * 1000 for r in rows if r["p"] is not None]
    ds = [r["d"] for r in rows if r["d"] is not None]
    t = db.q1("SELECT COUNT(*) n, COALESCE(SUM(pay),0) s FROM orders WHERE created_ts>=? AND status!='已取消' AND demo=0",
              _today0())
    return {"n": len(ws), "avg_wait": round(sum(ws) / len(ws), 1) if ws else None,
            "max_wait": round(max(ws), 1) if ws else None,
            "avg_push_ms": round(sum(ps) / len(ps)) if ps else None,
            "avg_make_min": round(sum(ds) / len(ds) / 60, 1) if ds else None, "orders": t["n"], "sales": t["s"]}


@router.post("/api/admin/orders/{oid}/ack", dependencies=[Depends(owner)])
def ack(oid: int):
    o = db.q1("SELECT * FROM orders WHERE id=?", oid)
    if not o:
        raise HTTPException(404)
    if not o["kitchen_ack_ts"]:
        db.x("UPDATE orders SET kitchen_ack_ts=? WHERE id=?", time.time(), oid)
        _push_order(db.order_full(oid))
    return order_view(db.order_full(oid))


@router.post("/api/admin/orders/{oid}/status", dependencies=[Depends(owner)])
def set_status(oid: int, body: dict):
    st = body.get("status")
    o = db.q1("SELECT * FROM orders WHERE id=?", oid)
    if not o:
        raise HTTPException(404)
    if st not in STATUSES:
        raise HTTPException(400, "状态不对")
    if o["status"] == "已取消":
        raise HTTPException(400, "订单已取消")
    now = time.time()
    db.x("UPDATE orders SET status=?, kitchen_ack_ts=COALESCE(kitchen_ack_ts,?), done_ts=? WHERE id=?",
         st, now, now if st == "已出餐" else o["done_ts"], oid)
    full = db.order_full(oid)
    _push_order(full)
    if st == "已取消":
        db.emit("order_cancelled", full)
    return order_view(full)


@router.post("/api/admin/orders/{oid}/paid", dependencies=[Depends(owner)])
def set_paid(oid: int, body: dict):
    db.x("UPDATE orders SET paid=? WHERE id=?", 1 if body.get("paid", True) else 0, oid)
    full = db.order_full(oid)
    _push_order(full)
    if full["paid"]:
        db.emit("order_paid", full)
    return order_view(full)


@router.post("/api/admin/orders", dependencies=[Depends(owner)])
def counter_order(body: dict):
    """店员在柜台替顾客下单（不会用手机的顾客）。"""
    return place_order(body, "柜台")


# ------------------------------------------------------------------ owner API: menu

@router.get("/api/admin/menu", dependencies=[Depends(owner)])
def admin_menu():
    rows = db.menu(include_inactive=True)
    hist = db.q("""SELECT h.*, m.name FROM price_history h JOIN menu_items m ON m.id=h.item_id
                   ORDER BY ts DESC LIMIT 30""")
    sold = {r["name"]: r["n"] for r in db.q("""SELECT oi.name, SUM(oi.qty) n FROM order_items oi JOIN orders o
                ON o.id=oi.order_id WHERE o.created_ts>=? AND o.status!='已取消' GROUP BY oi.name""", _today0())}
    for r in rows:
        r["today"] = sold.get(r["name"], 0)
        r["photo"] = photo_url(r["id"])
    return {"menu": rows, "history": hist, "version": db.menu_version()}


@router.post("/api/admin/menu/{iid}", dependencies=[Depends(owner)])
def admin_menu_update(iid: int, body: dict):
    try:
        return db.update_item(iid, **body)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/admin/menu", dependencies=[Depends(owner)])
def admin_menu_add(body: dict):
    try:
        return db.add_item(**body)
    except (ValueError, Exception) as e:
        raise HTTPException(400, f"没加上：{e}")


@router.get("/m/photo/{iid}.jpg")
def menu_photo(iid: int):
    f = PHOTOS / f"{int(iid)}.jpg"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


def _touch_menu(iid: int) -> dict:
    db.x("UPDATE menu_items SET updated_ts=? WHERE id=?", time.time(), iid)
    item = db.q1("SELECT * FROM menu_items WHERE id=?", iid)
    db.publish("menu", {"item": item, "version": db.menu_version()})
    return {**item, "photo": photo_url(iid)}


@router.post("/api/admin/menu/{iid}/photo", dependencies=[Depends(owner)])
async def admin_menu_photo(iid: int, file: UploadFile = File(...)):
    """店主拍一张菜品照片上传：转正方向、去掉 EXIF（含拍摄地点）、裁成 4:3、压到 800 像素宽，已打开的手机 1 秒内换上。"""
    from PIL import Image, ImageOps
    if not db.q1("SELECT 1 FROM menu_items WHERE id=?", iid):
        raise HTTPException(404, "没有这道菜")
    raw = await file.read()
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(400, "照片太大（超过 15 MB）")
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    except Exception:
        raise HTTPException(400, "不是能识别的图片（支持 JPG / PNG / WebP）")
    im = ImageOps.fit(im, (800, 600), method=Image.LANCZOS)
    PHOTOS.mkdir(parents=True, exist_ok=True)
    tmp = PHOTOS / f"{iid}.tmp"
    im.save(tmp, "JPEG", quality=85, optimize=True)  # 重新编码，不带原图 EXIF
    os.replace(tmp, PHOTOS / f"{iid}.jpg")
    return _touch_menu(iid)


@router.delete("/api/admin/menu/{iid}/photo", dependencies=[Depends(owner)])
def admin_menu_photo_delete(iid: int):
    (PHOTOS / f"{iid}.jpg").unlink(missing_ok=True)
    return _touch_menu(iid)


@router.post("/api/admin/soldout/reset", dependencies=[Depends(owner)])
def reset_soldout():
    """每天开门前一键恢复全部售罄。"""
    for m in db.menu():
        if m["sold_out"]:
            db.update_item(m["id"], sold_out=0)
    return {"ok": True}


# ------------------------------------------------------------------ owner API: tables & QR

@router.get("/api/admin/tables", dependencies=[Depends(owner)])
def list_tables(request: Request):
    base = public_base(request)
    return {"base": base, "custom": db.get("public_base") or "",
            "tables": [{**t, "url": f"{base}/m/?t={t['name']}"} for t in db.tables()]}


@router.post("/api/admin/tables", dependencies=[Depends(owner)])
def add_table(body: dict):
    name = str(body.get("name", "")).strip()[:12]
    if not name or any(ch in name for ch in "&?#/ "):
        raise HTTPException(400, "桌号不能为空，也不能有空格和符号")
    db.x("INSERT OR IGNORE INTO tables_(name,seats,sort) VALUES(?,?,?)", name, int(body.get("seats") or 4), 99)
    return {"ok": True}


@router.delete("/api/admin/tables/{name}", dependencies=[Depends(owner)])
def del_table(name: str):
    db.x("DELETE FROM tables_ WHERE name=?", name)
    return {"ok": True}


@router.post("/api/admin/public_base", dependencies=[Depends(owner)])
def set_base(body: dict):
    v = str(body.get("base", "")).strip().rstrip("/")
    if v and not v.startswith(("http://", "https://")):
        raise HTTPException(400, "地址要以 http:// 或 https:// 开头")
    db.put("public_base", v)
    return {"ok": True}


@router.get("/api/admin/qr.svg", dependencies=[Depends(owner)])
def qr_svg(request: Request, t: str):
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(f"{public_base(request)}/m/?t={t}", image_factory=qrcode.image.svg.SvgPathImage, box_size=10,
                      border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ owner API: demo data

@router.post("/api/admin/demo/seed", dependencies=[Depends(owner)])
def demo_seed():
    r = demo.seed()
    db.emit("demo_seeded", r)
    return r


@router.post("/api/admin/demo/purge", dependencies=[Depends(owner)])
def demo_purge():
    return demo.purge()


@router.get("/api/admin/demo/state", dependencies=[Depends(owner)])
def demo_state():
    return {"seeded": db.get("demo_seeded"),
            "demo_orders": db.q1("SELECT COUNT(*) n FROM orders WHERE demo=1")["n"],
            "real_orders": db.q1("SELECT COUNT(*) n FROM orders WHERE demo=0")["n"]}
