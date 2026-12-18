"""#20 门店海报和图文 — owner page /admin/posters and its API (part of the shared shop back office)."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE))

from shop import db  # noqa: E402
from shop.app import owner, owner_page  # noqa: E402

import o20_aigc as aigc  # noqa: E402
import o20_build as build  # noqa: E402
import o20_copy as copymod  # noqa: E402

router = APIRouter()
_job = {"running": False, "msg": "", "error": "", "started": 0, "finished": 0}
_lock = threading.Lock()


def _inputs_sig() -> str:
    """Everything the outputs depend on: menu, shop profile, own photos, QR address."""
    up = build.data_dir() / "uploads"
    photos = sorted((p.name, int(p.stat().st_mtime)) for p in up.glob("*"))
    payload = [[(m["name"], m["price"], m["category"], m["descr"]) for m in db.menu()], db.shop(), photos,
               build.order_url()]
    return hashlib.sha1(json.dumps(payload, ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def _manifest() -> dict | None:
    p = build.data_dir() / "out" / "manifest.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def _copy() -> dict:
    c = db.get("o20_copy")
    return c or copymod.default_copy(db.shop(), db.menu())


def _run_build():
    try:
        sig = _inputs_sig()
        info = build.build(copy=_copy(), progress=lambda s: _job.update(msg=s))
        info["inputs_sig"] = sig
        (build.data_dir() / "out" / "manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=1),
                                                                 "utf-8")
        _job.update(error="")
    except Exception as e:  # shown to the owner
        import traceback
        traceback.print_exc()
        _job.update(error=str(e))
    finally:
        _job.update(running=False, finished=time.time())


def start_build() -> bool:
    with _lock:
        if _job["running"]:
            return False
        _job.update(running=True, msg="开始出图", error="", started=time.time())
    threading.Thread(target=_run_build, daemon=True).start()
    return True


@router.get("/admin/posters")
def page(request: Request):
    return owner_page(request, HERE / "static" / "index.html")


@router.get("/api/admin/posters/state", dependencies=[Depends(owner)])
def state():
    info = _manifest()
    if info is None and not _job["running"]:
        start_build()
    cur_prices = {m["name"]: m["price"] for m in db.menu()}
    changes = []
    if info:
        old = info.get("prices", {})
        for n, p in cur_prices.items():
            if n not in old:
                changes.append(f"新增 {n} {build.y(p)} 元")
            elif old[n] != p:
                changes.append(f"{n} {build.y(old[n])} → {build.y(p)} 元")
        for n in old:
            if n not in cur_prices:
                changes.append(f"下架 {n}")
    slots = []
    for k, (label, hint) in build.SLOTS.items():
        p, ai = build.slot_image(k)
        slots.append({"slot": k, "label": label, "hint": hint, "ai": ai, "exists": p.exists(),
                      "v": int(p.stat().st_mtime) if p.exists() else 0})
    c = _copy()
    return {"job": _job, "built": info, "stale": bool(info) and info.get("inputs_sig") != _inputs_sig(),
            "price_changes": changes, "slots": slots, "copy": c, "copy_check": copymod.check_copy(c),
            "order_url": build.order_url(), "shop": db.shop()}


@router.post("/api/admin/posters/build", dependencies=[Depends(owner)])
def do_build():
    return {"started": start_build(), "job": _job}


@router.get("/api/admin/posters/file/{name}", dependencies=[Depends(owner)])
def get_file(name: str, dl: int = 0):
    p = build.data_dir() / "out" / Path(name).name
    if not p.exists() or p.name.startswith("."):
        raise HTTPException(404)
    return FileResponse(p, filename=p.name if dl else None, headers={"Cache-Control": "no-store"})


@router.get("/api/admin/posters/slot/{slot}", dependencies=[Depends(owner)])
def slot_thumb(slot: str):
    if slot not in build.SLOTS:
        raise HTTPException(404)
    p, _ = build.slot_image(slot)
    if not p.exists():
        raise HTTPException(404)
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
    im.thumbnail((480, 480))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/api/admin/posters/slot/{slot}", dependencies=[Depends(owner)])
async def upload(slot: str, file: UploadFile = File(...)):
    """Owner's own photo for a slot. Photos that carry an AIGC label stay marked as AI-generated."""
    if slot not in build.SLOTS:
        raise HTTPException(404)
    raw = await file.read()
    if len(raw) > 30 * 1024 * 1024:
        raise HTTPException(413, "照片太大（超过 30 MB）")
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception:
        raise HTTPException(400, "不是图片文件")
    up = build.data_dir() / "uploads"
    tmp = up / f".{slot}_check{Path(file.filename or 'x.jpg').suffix.lower() or '.jpg'}"
    tmp.write_bytes(raw)
    labelled = aigc.read(tmp).get("fields") if tmp.suffix in (".png", ".jpg", ".jpeg") else None
    tmp.unlink(missing_ok=True)
    if labelled:
        raise HTTPException(400, "这张图带有 AI 生成标识，不能当作店主实拍照片上传；要用 AI 图请保留默认示意图")
    im = ImageOps.exif_transpose(im).convert("RGB")
    if min(im.size) < 800:
        warn = f"照片只有 {im.size[0]}×{im.size[1]} 像素，印 A2 海报会发虚，建议用手机原图（3000 像素以上）"
    else:
        warn = ""
    for old in up.glob(f"{slot}.*"):
        old.unlink()
    im.save(up / f"{slot}.jpg", "JPEG", quality=93)
    from o20_layout import load_image
    load_image.cache_clear()
    return {"ok": True, "warn": warn, "size": im.size}


@router.delete("/api/admin/posters/slot/{slot}", dependencies=[Depends(owner)])
def remove_upload(slot: str):
    for old in (build.data_dir() / "uploads").glob(f"{slot}.*"):
        old.unlink()
    from o20_layout import load_image
    load_image.cache_clear()
    return {"ok": True}


@router.post("/api/admin/posters/check", dependencies=[Depends(owner)])
def check(body: dict):
    return {"hits": copymod.check(str(body.get("text", "")))}


@router.post("/api/admin/posters/copy", dependencies=[Depends(owner)])
def save_copy(body: dict):
    keys = ["xhs_title", "xhs_body", "xhs_tags", "dp_title", "dp_body"]
    c = {k: str(body.get(k, ""))[:5000] for k in keys}
    db.put("o20_copy", c)
    out = build.data_dir() / "out"
    if out.exists():  # keep the packaged text in step without a full rebuild
        (out / "小红书文案.txt").write_text(f"{c['xhs_title']}\n\n{c['xhs_body']}\n\n{c['xhs_tags']}\n", "utf-8")
        (out / "大众点评文案.txt").write_text(f"{c['dp_title']}\n\n{c['dp_body']}\n", "utf-8")
    return {"copy": c, "check": copymod.check_copy(c)}


@router.post("/api/admin/posters/copy/reset", dependencies=[Depends(owner)])
def reset_copy():
    db.put("o20_copy", None)
    c = copymod.default_copy(db.shop(), db.menu())
    return {"copy": c, "check": copymod.check_copy(c)}


@router.get("/api/admin/posters/zip", dependencies=[Depends(owner)])
def download_zip():
    info = _manifest()
    if not info:
        raise HTTPException(409, "还没有出图，先点「重新出图」")
    cc = copymod.check_copy(_copy())
    if cc["total"] or not cc["title_ok"]:
        raise HTTPException(409, f"文案里还有 {cc['total']} 处极限词或功效词（或标题超过 20 字），改完再导出")
    bad = [r["file"] for r in info["audit"] if not r["ok"]]
    if bad:
        raise HTTPException(409, "AI 标识自检没通过：" + "、".join(bad[:5]))
    data = build.make_zip(info, True)
    name = f"{db.shop()['name']}_海报菜单图文_{time.strftime('%Y%m%d')}.zip"
    from urllib.parse import quote
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/api/admin/posters/audit", dependencies=[Depends(owner)])
def audit():
    info = _manifest()
    if not info:
        return []
    return build.label_audit(build.data_dir() / "out", info["items"])
