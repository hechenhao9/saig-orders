"""#26 extras: saved 3D renders, venue photos with the design composited in, the client proposal PDF and the
one-click package (ZIP). Every render and composite carries the 「效果示意」 mark (red line of #26)."""
from __future__ import annotations

import base64
import io
import json
import re
import time
import zipfile
from pathlib import Path
from urllib.parse import quote as urlq

import numpy as np
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageDraw

from . import art, drawing, store, xlsx
from .fonts import font
from .money import fen_to_yuan

router = APIRouter()
MARK = "效果示意图 · 非实景 · 尺寸以点位图为准"


def _safe(name: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", name)[:60] or "img"


def watermark(img: Image.Image, text: str = MARK) -> Image.Image:
    """Corner label + a faint diagonal band: readable on any background, cannot be mistaken for a photo."""
    img = img.convert("RGB")
    w, h = img.size
    g = ImageDraw.Draw(img, "RGBA")
    f = font(max(14, w // 55), True)
    tw = g.textlength(text, font=f)
    pad = f.size // 2
    g.rounded_rectangle([pad, pad, pad * 3 + tw, pad * 3 + f.size], radius=pad, fill=(0, 0, 0, 150))
    g.text((pad * 2, pad * 2), text, font=f, fill=(255, 255, 255, 255))
    big = font(max(24, w // 14), True)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lg = ImageDraw.Draw(layer)
    lg.text((w / 2, h / 2), "效果示意", font=big, fill=(255, 255, 255, 46), anchor="mm")
    layer = layer.rotate(18, center=(w / 2, h / 2))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    return img


def _save_render(pid: str, img: Image.Image, name: str, kind: str, marked: bool) -> dict:
    p = store.load(pid)
    d = store.pdir(pid) / "renders"
    d.mkdir(exist_ok=True)
    if not marked:
        img = watermark(img)
    fn = f"{_safe(name)}.jpg"
    img.save(d / fn, quality=90)
    p["renders"] = [r for r in p.get("renders", []) if r["file"] != fn] + [{"file": fn, "name": name, "kind": kind, "ts": time.time()}]
    p.setdefault("timings", {})["renders_done"] = time.time()
    store.save(p)
    return {"file": fn, "name": name}


@router.post("/api/projects/{pid}/renders")
def add_render(pid: str, body: dict):
    """3D views captured in the browser (data URL). The page already draws the mark; we check and add it anyway."""
    data = body.get("data", "")
    if "," not in data:
        raise HTTPException(400, "没有图片数据")
    img = Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1])))
    return _save_render(pid, img, body.get("name") or "效果图", "3d", marked=False)


@router.get("/api/projects/{pid}/renders/{fn}")
def get_render(pid: str, fn: str):
    f = store.pdir(pid) / "renders" / Path(fn).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f)


@router.delete("/api/projects/{pid}/renders")
def clear_renders(pid: str):
    p = store.load(pid)
    d = store.pdir(pid) / "renders"
    for r in p.get("renders", []):
        (d / r["file"]).unlink(missing_ok=True)
    p["renders"] = []
    store.save(p)
    return {"ok": True}


@router.post("/api/projects/{pid}/photos")
async def add_photo(pid: str, file: UploadFile = File(...)):
    p = store.load(pid)
    data = await file.read()
    try:
        img = Image.open(io.BytesIO(data))
        img = img.convert("RGB")
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "不是图片") from None
    from PIL import ImageOps

    img = ImageOps.exif_transpose(img)
    if max(img.size) > 2400:
        img.thumbnail((2400, 2400))
    elif max(img.size) < 1200:  # small web pictures: enlarge so the composite stays readable
        k = 1200 / max(img.size)
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    d = store.pdir(pid) / "photos_venue"
    d.mkdir(exist_ok=True)
    fn = time.strftime("venue-%Y%m%d-%H%M%S") + f"-{len(p.get('photos', []))}.jpg"
    img.save(d / fn, quality=90)
    p.setdefault("photos", []).append({"file": fn, "name": file.filename, "w": img.width, "h": img.height})
    store.save(p)
    return {"file": fn, "w": img.width, "h": img.height}


@router.get("/api/projects/{pid}/photos/{fn}")
def get_photo(pid: str, fn: str):
    f = store.pdir(pid) / "photos_venue" / Path(fn).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f)


def composite(photo: Image.Image, design: Image.Image, quad) -> Image.Image:
    """Warp the design onto the four clicked corners (TL, TR, BR, BL) and keep the photo's light on it."""
    import cv2

    ph = np.array(photo.convert("RGB")).astype(np.float32)
    ds = np.array(design.convert("RGB")).astype(np.float32)
    h, w = ds.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32(quad)
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(ds, M, (ph.shape[1], ph.shape[0]), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.ones((h, w), np.float32), M, (ph.shape[1], ph.shape[0]))
    mask = cv2.GaussianBlur(mask, (3, 3), 0)[..., None]
    # light from the photo: heavily blurred luminance of the covered area, normalised around 1
    lum = cv2.cvtColor(ph.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    lum = cv2.GaussianBlur(lum, (0, 0), 25)
    m = mask[..., 0] > 0.5
    ref = float(np.median(lum[m])) if m.any() else 128.0
    shade = np.clip(lum / max(ref, 1), 0.75, 1.15)[..., None]
    out = ph * (1 - mask) + np.clip(warped * shade, 0, 255) * mask
    # thin truss frame so it reads as a built backdrop
    res = Image.fromarray(out.clip(0, 255).astype(np.uint8))
    g = ImageDraw.Draw(res)
    g.line([tuple(q) for q in quad] + [tuple(quad[0])], fill=(60, 60, 60), width=max(2, photo.width // 400))
    return res


@router.post("/api/projects/{pid}/composite")
def make_composite(pid: str, body: dict):
    p = store.load(pid)
    fn = Path(body.get("photo", "")).name
    f = store.pdir(pid) / "photos_venue" / fn
    if not f.exists():
        raise HTTPException(404, "先上传现场照片")
    quad = body.get("quad")
    if not quad or len(quad) != 4:
        raise HTTPException(400, "请在照片上依次点 4 个角：左上、右上、右下、左下")
    item = body.get("item_no") or next((g["item_no"] for g in p["bom"] if g["kind"] == "backdrop"), None)
    if not item:
        raise HTTPException(400, "方案里没有背景板")
    design = Image.open(store.art_file(pid, item, 2000))
    img = composite(Image.open(f), design, quad)
    name = body.get("name") or f"现场照片合成-{item}"
    return _save_render(pid, img, name, "photo", marked=False)


# ---------------------------------------------------------------- proposal PDF
def proposal_pdf(p: dict) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    from .prepress import pdf_font

    F = pdf_font()
    W, H = landscape(A4)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"{p['brief'].get('title', '')} 活动布置方案")
    b, v, q = p["brief"], p["venue"], p["quote"]
    page = [0]

    def foot():
        page[0] += 1
        c.setFont(F, 8)
        c.setFillColorRGB(0.45, 0.45, 0.5)
        c.drawString(15 * mm, 8 * mm, f"{b.get('title', '')} · 活动布置方案 · 蜂鸟活动工作台生成 {time.strftime('%Y-%m-%d %H:%M')}")
        c.drawRightString(W - 15 * mm, 8 * mm, f"第 {page[0]} 页")
        c.showPage()

    def img_fit(img, x, y, w, h):
        iw, ih = img.size
        s = min(w / iw, h / ih)
        c.drawImage(ImageReader(img), x + (w - iw * s) / 2, y + (h - ih * s) / 2, iw * s, ih * s)

    def title(t, sub=""):
        c.setFillColorRGB(0.06, 0.09, 0.16)
        c.setFont(F, 18)
        c.drawString(15 * mm, H - 18 * mm, t)
        if sub:
            c.setFont(F, 9)
            c.setFillColorRGB(0.4, 0.42, 0.48)
            c.drawString(15 * mm, H - 24 * mm, sub)

    renders = [r for r in p.get("renders", []) if (store.pdir(p["id"]) / "renders" / r["file"]).exists()]
    # cover
    col = b.get("colors", ["#1d4ed8"])[0].lstrip("#")
    c.setFillColorRGB(*[int(col[i:i + 2], 16) / 255 for i in (0, 2, 4)])
    c.rect(0, 0, W, H, fill=1, stroke=0)
    if renders:
        img_fit(Image.open(store.pdir(p["id"]) / "renders" / renders[0]["file"]), 15 * mm, 40 * mm, W - 30 * mm, H - 80 * mm)
    c.setFillColorRGB(1, 1, 1)
    c.setFont(F, 26)
    c.drawString(15 * mm, H - 22 * mm, b.get("title", ""))
    c.setFont(F, 12)
    c.drawString(15 * mm, H - 31 * mm, f"活动布置方案　{b.get('type_name', '')} · {b.get('guests')} 人 · {b.get('date', '')} · {v['name']}")
    c.setFont(F, 10)
    c.drawString(15 * mm, 30 * mm, f"价税合计 ¥{fen_to_yuan(q['total_fen']):,}（{q['total_daxie']}）")
    c.drawString(15 * mm, 24 * mm, "效果图为示意，非实景；尺寸、数量以点位图和物料清单为准。")
    foot()
    # plan
    title("点位图", f"场地 {v['width'] / 1000:g}m × {v['depth'] / 1000:g}m，层高 {v.get('height', 0) / 1000:g}m；单位 mm；点位编号与物料清单、施工打卡、印刷文件一致")
    img_fit(drawing.png(p, px_per_m=70), 15 * mm, 15 * mm, W - 30 * mm, H - 45 * mm)
    foot()
    # renders, 2 per page
    for i in range(0, len(renders), 2):
        title("效果图（示意）", "三维示意按点位图尺寸生成，画面为设计初稿；每张图均标注“效果示意”")
        for k, r in enumerate(renders[i:i + 2]):
            img_fit(Image.open(store.pdir(p["id"]) / "renders" / r["file"]), 15 * mm + k * (W - 30 * mm) / 2, 22 * mm,
                    (W - 34 * mm) / 2, H - 55 * mm)
            c.setFont(F, 10)
            c.setFillColorRGB(0.2, 0.2, 0.25)
            c.drawString(15 * mm + k * (W - 30 * mm) / 2, 16 * mm, r["name"])
        foot()
    # design drafts
    items = art.print_items(p)
    if items:
        title("物料画面初稿", "设计师在此基础上修改，上传终稿后点位、打卡比对和印刷文件自动使用终稿")
        n = len(items)
        cols = 5
        cw, chh = (W - 30 * mm) / cols, (H - 45 * mm) / ((n + cols - 1) // cols)
        for k, it in enumerate(items):
            x, y = 15 * mm + (k % cols) * cw, H - 30 * mm - (k // cols + 1) * chh
            img_fit(Image.open(store.art_file(p["id"], it["item_no"], 600)), x + 2 * mm, y + 9 * mm, cw - 4 * mm, chh - 12 * mm)
            c.setFont(F, 8)
            c.setFillColorRGB(0.2, 0.2, 0.25)
            c.drawCentredString(x + cw / 2, y + 4 * mm, f"{it['item_no']} {it['name']} {it['w']}×{it['h']}mm ×{it['qty']}")
        foot()

    def table(head, rows, widths, top_title, sub=""):
        y = None
        i = 0
        while i < len(rows) or y is None:
            title(top_title, sub)
            y = H - 34 * mm
            c.setFont(F, 8.5)
            x = 15 * mm
            c.setFillColorRGB(0.86, 0.92, 1)
            c.rect(15 * mm, y - 2 * mm, sum(widths) * mm, 7 * mm, fill=1, stroke=0)
            c.setFillColorRGB(0.1, 0.1, 0.15)
            for hd, w_ in zip(head, widths):
                c.drawString(x + 1.5 * mm, y, hd)
                x += w_ * mm
            y -= 7 * mm
            while i < len(rows) and y > 22 * mm:
                x = 15 * mm
                for k, (cell, w_) in enumerate(zip(rows[i], widths)):
                    s = str(cell)
                    while c.stringWidth(s, F, 8.5) > (w_ - 2) * mm and len(s) > 1:
                        s = s[:-1]
                    if k >= len(head) - 2 and head[k].endswith(("元)", "(元)")):
                        c.drawRightString(x + (w_ - 1.5) * mm, y, s)
                    else:
                        c.drawString(x + 1.5 * mm, y, s)
                    x += w_ * mm
                c.setStrokeColorRGB(0.88, 0.89, 0.92)
                c.line(15 * mm, y - 2 * mm, 15 * mm + sum(widths) * mm, y - 2 * mm)
                y -= 6.2 * mm
                i += 1
            if i < len(rows):
                foot()
        return y

    rows = [[k + 1, g["item_no"], g["name"], g["spec"], g["material"], g["qty"], g["unit"], "、".join(g.get("points", []))[:40]]
            for k, g in enumerate(p["bom"])]
    table(["序号", "物料编号", "名称", "规格", "材质", "数量", "单位", "点位"], rows, [12, 22, 26, 32, 88, 14, 12, 61], "物料清单")
    foot()
    rows = [[k + 1, l["item_no"], l["name"], l["spec"], l["unit"], l["qty"], l.get("area_each") or "", f"{fen_to_yuan(l['price_fen']):,}",
             f"{fen_to_yuan(l['amount_fen']):,}"] for k, l in enumerate(q["lines"])]
    y = table(["序号", "编号", "项目", "规格", "单位", "数量", "单件面积", "单价(元)", "金额(元)"], rows,
              [12, 20, 30, 70, 14, 16, 20, 33, 35], "报价单", f"价格表：{q.get('price_title', '示例价格表（自拟，可修改）')}")
    tot = [("小计", q["subtotal_fen"]), (f"管理费 {float(q['mgmt_rate']) * 100:g}%", q["mgmt_fen"]), ("不含税合计", q["pretax_fen"]),
           (f"税额 {float(q['tax_rate']) * 100:g}%", q["tax_fen"]), ("价税合计", q["total_fen"])]
    if y < 60 * mm:
        foot()
        title("报价单（合计）")
        y = H - 34 * mm
    for label, fen in tot:
        y -= 6.5 * mm
        c.setFont(F, 10)
        c.drawRightString(W - 60 * mm, y, label)
        c.drawRightString(W - 25 * mm, y, f"{fen_to_yuan(fen):,}")
    y -= 8 * mm
    c.setFont(F, 11)
    c.drawRightString(W - 25 * mm, y, f"大写：人民币{q['total_daxie']}")
    foot()
    c.save()
    return buf.getvalue()


@router.get("/api/projects/{pid}/proposal.pdf")
def get_proposal(pid: str):
    p = store.load(pid)
    return Response(proposal_pdf(p), media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{urlq(p['name'] + '_方案书.pdf')}"})


def package(p: dict) -> bytes:
    """Everything the designer forwards to the client, plus editable sources."""
    buf = io.BytesIO()
    d = store.pdir(p["id"])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("01_方案书.pdf", proposal_pdf(p))
        z.writestr("02_点位图.png", drawing.png_bytes(drawing.png(p, px_per_m=80)))
        z.writestr("02_点位图.svg", drawing.svg(p))
        z.writestr("02_点位图（CAD可编辑）.dxf", drawing.dxf(p))
        for r in p.get("renders", []):
            f = d / "renders" / r["file"]
            if f.exists():
                z.write(f, f"03_效果图（示意）/{r['file']}")
        z.writestr("04_物料清单.xlsx", xlsx.bom_xlsx(p))
        z.writestr("05_报价单.xlsx", xlsx.quote_xlsx(p))
        for it in art.print_items(p):
            z.write(store.art_file(p["id"], it["item_no"], 1600), f"06_物料画面初稿/{it['item_no']}_{it['name']}.png")
        z.writestr("project.json", json.dumps({k: p[k] for k in ("venue", "brief", "points", "extras", "stats", "checks", "bom", "quote")},
                                              ensure_ascii=False, indent=1))
        t = p.get("timings", {})
        z.writestr("说明.txt", "\n".join([
            f"{p['brief'].get('title', '')} 活动布置方案包", f"场地：{p['venue']['name']}",
            "01 方案书：发客户的 PDF（封面、点位图、效果图、物料画面、物料清单、报价单）",
            "02 点位图：PNG 看图，SVG 可无损缩放，DXF 可在 AutoCAD/中望 CAD 中继续编辑（单位 mm）",
            "03 效果图：均为示意，非实景", "04/05 物料清单和报价单：Excel，可直接修改", "06 物料画面初稿：设计师在此基础上出终稿",
            "project.json：工作台项目数据，可导回工作台", f"生成：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        ] + ([f"从生成方案到出齐用时：{t['renders_done'] - t['start']:.1f} 秒"] if t.get("renders_done") and t.get("start") else [])))
    p.setdefault("timings", {})["package_done"] = time.time()
    store.save(p)
    return buf.getvalue()


@router.get("/api/projects/{pid}/package.zip")
def get_package(pid: str):
    p = store.load(pid)
    return Response(package(p), media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{urlq(p['name'] + '_方案包.zip')}"})
