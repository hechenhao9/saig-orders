"""#29 设计稿一键出印刷文件: size table + design files -> one print-ready PDF per 物料编号, then read every PDF back.

Per file: MediaBox = 成品 + 2×出血 + 2×版边（slug）; TrimBox = 成品; BleedBox = 成品 + 2×出血.
Crop marks, registration marks and a CMYK colour bar sit in the slug, with a text line naming the item.
A design without bleed gets its bleed by mirroring the edges; a design that already includes bleed is used as
is; a design whose proportions differ is fitted (铺满裁切 / 留白 / 拉伸) and flagged.
Pages over 5080 mm (the 200-inch PDF limit) are written at 1:10 with /UserUnit 10, so a viewer reads real size.
Everything is local: designs and PDFs never leave this machine.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time
from pathlib import Path

from PIL import Image, ImageOps

from . import art, catalog

Image.MAX_IMAGE_PIXELS = 400_000_000
MM = 72 / 25.4  # points per mm
PDF_LIMIT_MM = 5080  # 200 in
PROCESSES = ("喷绘", "写真", "印刷")
FIT_MODES = {"cover": "等比铺满裁切", "contain": "等比留白", "stretch": "拉伸"}
FIT_ALIASES = {"铺满": "cover", "裁切": "cover", "cover": "cover", "留白": "contain", "contain": "contain",
               "拉伸": "stretch", "stretch": "stretch"}
DEFAULT_BLEED = {"喷绘": 50, "写真": 3, "印刷": 3}
JOBS = catalog.DATA / "print"
NAME_RE = re.compile(r"^[A-Za-z]+-\d{2}_[^_]+_\d+x\d+mm_[^_]+_\d+份(_1比10)?\.pdf$")

COLUMNS = ["物料编号", "名称", "成品宽(mm)", "成品高(mm)", "出血(mm)", "材质", "工艺", "数量", "单双面", "设计稿文件",
           "设计稿含出血", "适配方式"]
SYNONYMS = {
    "item_no": ["物料编号", "编号", "物料号", "item", "code"],
    "name": ["名称", "物料名称", "品名", "物料", "项目名称"],
    "w": ["成品宽", "宽", "宽度", "w", "width"],
    "h": ["成品高", "高", "高度", "h", "height"],
    "size": ["尺寸", "规格", "成品尺寸"],
    "bleed": ["出血"],
    "material": ["材质", "材料", "材质说明"],
    "process": ["工艺", "印刷方式", "工艺类型"],
    "qty": ["数量", "份数"],
    "double": ["单双面", "面数", "双面"],
    "design": ["设计稿", "设计稿文件", "文件名", "文件"],
    "has_bleed": ["设计稿含出血", "含出血"],
    "fit": ["适配方式", "适配", "比例处理"],
}


# ------------------------------------------------------------------ size table
def material_short(material: str) -> str:
    segs = re.split(r"[+＋]", material or "")
    keys = ("喷绘", "写真", "纸", "PVC", "KT", "布", "板", "膜")
    seg = next((s for s in segs if any(k in s for k in keys)), segs[0] if segs else "")
    seg = re.split(r"[（(]", seg)[0]
    seg = re.sub(r"\d+\s*[×xX*]\s*\d+", "", seg)
    seg = re.sub(r"\s+", "", seg)
    return seg[:12] or "未注明"


def infer_process(material: str, w: float, h: float) -> str:
    m = material or ""
    for k in PROCESSES:
        if k in m:
            return k
    if any(k in m for k in ("铜版纸", "卡纸", "纸")):
        return "印刷"
    return "喷绘" if max(w, h) > 3000 else "写真" if max(w, h) > 400 else "印刷"


def sanitize(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s_]+', "", str(s))
    return s or "未命名"


def file_name(row: dict) -> str:
    big = page_scale(row) > 1
    return (f"{sanitize(row['item_no'])}_{sanitize(row['name'])}_{int(row['w'])}x{int(row['h'])}mm_"
            f"{sanitize(material_short(row['material']))}_{int(row['qty'])}份{'_1比10' if big else ''}.pdf")


def normalize_row(r: dict) -> dict:
    """Fill defaults and validate one size-table row. Raises ValueError with a readable message."""
    row = dict(r)
    if not str(row.get("item_no") or "").strip():
        raise ValueError("缺少物料编号")
    row["item_no"] = str(row["item_no"]).strip()
    row["name"] = str(row.get("name") or row["item_no"]).strip()
    try:
        row["w"], row["h"] = float(row["w"]), float(row["h"])
    except (TypeError, ValueError, KeyError):
        raise ValueError(f"{row['item_no']} 成品尺寸不是数字") from None
    if row["w"] <= 0 or row["h"] <= 0:
        raise ValueError(f"{row['item_no']} 成品尺寸必须大于 0")
    row["w"], row["h"] = round(row["w"], 1), round(row["h"], 1)
    if row["w"] == int(row["w"]):
        row["w"] = int(row["w"])
    if row["h"] == int(row["h"]):
        row["h"] = int(row["h"])
    row["material"] = str(row.get("material") or "").strip()
    proc = str(row.get("process") or "").strip()
    row["process"] = proc if proc in PROCESSES else infer_process(row["material"], row["w"], row["h"])
    b = row.get("bleed")
    row["bleed"] = float(b) if b not in (None, "") else DEFAULT_BLEED[row["process"]]
    if row["bleed"] < 0 or row["bleed"] > 200:
        raise ValueError(f"{row['item_no']} 出血 {row['bleed']}mm 不合理")
    if row["bleed"] == int(row["bleed"]):
        row["bleed"] = int(row["bleed"])
    try:
        row["qty"] = max(1, int(float(row.get("qty") or 1)))
    except ValueError:
        raise ValueError(f"{row['item_no']} 数量不是数字") from None
    d = row.get("double")
    row["double"] = d is True or str(d).strip() in ("双面", "2", "是", "双", "True", "true")
    hb = str(row.get("has_bleed") or "自动").strip()
    row["has_bleed"] = {"是": "yes", "含": "yes", "yes": "yes", "否": "no", "不含": "no", "no": "no"}.get(hb, "auto")
    row["fit"] = FIT_ALIASES.get(str(row.get("fit") or "cover").strip()[:2], FIT_ALIASES.get(str(row.get("fit") or "").strip(), "cover"))
    row["dpi_min"] = art.DPI_MIN[row["process"]]
    row["file"] = file_name(row)
    return row


def _hdr_key(text: str) -> str | None:
    t = re.sub(r"[\s（）()]|mm|㎜", "", str(text or "")).lower()
    if not t:
        return None
    for key, syns in SYNONYMS.items():
        for s in syns:
            s2 = re.sub(r"[\s（）()]|mm", "", s).lower()
            if t == s2:
                return key
    for key, syns in SYNONYMS.items():
        for s in syns:
            if len(s) >= 2 and s.lower() in t:
                return key
    return None


def parse_table(data: bytes, filename: str) -> list[dict]:
    """Read a size table (xlsx/xls/csv). The header row is found by synonyms, so column order is free."""
    rows: list[list] = []
    fn = filename.lower()
    if fn.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws = wb.active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    else:
        for enc in ("utf-8-sig", "gb18030"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("表格编码无法识别（请用 UTF-8 或 GBK 的 CSV，或 xlsx）")
        rows = list(csv.reader(io.StringIO(text)))
    hdr_i, cols = None, {}
    for i, r in enumerate(rows[:15]):
        m = {}
        for j, c in enumerate(r):
            k = _hdr_key(c)
            if k and k not in m:
                m[k] = j
        if "item_no" in m and (("w" in m and "h" in m) or "size" in m):
            hdr_i, cols = i, m
            break
    if hdr_i is None:
        raise ValueError("没找到表头：至少需要“物料编号”和“成品宽/成品高”（或“尺寸”）列，可下载模板对照")
    out = []
    for r in rows[hdr_i + 1:]:
        get = lambda k: (r[cols[k]] if k in cols and cols[k] < len(r) else None)  # noqa: E731
        if not get("item_no") or str(get("item_no")).strip() in ("", "合计", "小计"):
            continue
        rec = {k: get(k) for k in SYNONYMS}
        if (rec.get("w") in (None, "") or rec.get("h") in (None, "")) and rec.get("size"):
            m = re.search(r"(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)", str(rec["size"]))
            if m:
                rec["w"], rec["h"] = m.group(1), m.group(2)
        rec.pop("size", None)
        out.append(rec)
    return out


def template_xlsx() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "尺寸表"
    ws.append(COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="CCFBF1")
    ws.append(["YLB-01", "入口易拉宝", 800, 2000, 3, "PP 背胶写真 + 铝合金易拉宝架", "写真", 2, "单面", "YLB-01.jpg", "自动", "铺满裁切"])
    ws.append(["BJB-01", "主背景板", 6000, 3000, 50, "550g 喷绘布", "喷绘", 1, "单面", "BJB-01.jpg", "自动", "铺满裁切"])
    for col, w in zip("ABCDEFGHIJKL", (10, 14, 11, 11, 9, 30, 7, 7, 8, 16, 12, 11)):
        ws.column_dimensions[col].width = w
    ws2 = wb.create_sheet("填写说明")
    for line in ["物料编号：文件按它命名，设计稿文件名里包含物料编号即可自动匹配。",
                 "出血：留空按工艺默认（喷绘 50mm、写真 3mm、印刷 3mm）。",
                 "工艺：喷绘 / 写真 / 印刷，决定分辨率要求（≥25 / ≥72 / ≥250 dpi）。留空按材质推断。",
                 "设计稿含出血：自动 / 是 / 否。自动＝按画面比例判断；不含出血时自动镜像延展出血。",
                 "适配方式：设计稿比例与成品不一致时的处理：铺满裁切（默认）/ 留白 / 拉伸。"]:
        ws2.append([line])
    ws2.column_dimensions["A"].width = 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ design images
def load_design(path: Path, target_dpi: float | None = None, bleed_mm=None) -> Image.Image:
    """Open PNG/JPG/TIFF/WebP, or render page 1 of a PDF (at the process's dpi for the bleed size)."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(path))
        page = doc[0]
        w_pt, h_pt = page.get_size()
        scale = 300 / 72
        if target_dpi and bleed_mm:
            scale = target_dpi * (bleed_mm[0] / 25.4) / w_pt
        scale = min(scale, 12000 / max(w_pt, h_pt))
        img = page.render(scale=scale).to_pil().convert("RGB")
        doc.close()
        return img
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, "white")
        im2 = img.convert("RGBA")
        bg.paste(im2, mask=im2.split()[-1])
        return bg
    if img.mode == "CMYK":
        return img  # keep CMYK data as delivered
    return img.convert("RGB")


def image_size(path: Path) -> tuple[int, int]:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(path))
        w, h = doc[0].get_size()
        doc.close()
        return int(w / 72 * 300), int(h / 72 * 300)  # nominal: rendered at 300 dpi of its own size
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        return im.size


def analyse(row: dict, px: tuple[int, int]) -> dict:
    """How the design maps onto the bleed box: bleed handling, fit, effective dpi, warnings."""
    W, H = px
    tw, th, b = row["w"], row["h"], row["bleed"]
    bw, bh = tw + 2 * b, th + 2 * b
    a = W / H
    d_trim = abs(a / (tw / th) - 1)
    d_bleed = abs(a / (bw / bh) - 1)
    warnings = []
    if row.get("has_bleed") == "yes":
        mode = "has_bleed"
    elif row.get("has_bleed") == "no":
        mode = "mirror"
    elif b > 0 and d_bleed < d_trim and d_bleed <= 0.02:
        mode = "has_bleed"
    elif d_trim <= 0.02:
        mode = "mirror"
    else:
        mode = "fit"
    if mode == "has_bleed":
        ref_w, ref_h = bw, bh
        diff = d_bleed
    else:
        ref_w, ref_h = tw, th
        diff = d_trim
    fit = row.get("fit", "cover")
    if diff > 0.02:
        warnings.append(f"设计稿比例 {W}:{H} 与{'含出血尺寸' if mode == 'has_bleed' else '成品'}差 {diff * 100:.1f}%，按“{FIT_MODES[fit]}”处理")
        if mode != "has_bleed":
            mode = "fit"
    sx, sy = W / ref_w, H / ref_h  # px per mm on each axis
    if diff <= 0.02:
        ppm = min(sx, sy)
    elif fit == "cover":
        ppm = _cover_ppm(sx, sy)
    elif fit == "contain":
        ppm = max(sx, sy)
    else:
        ppm = min(sx, sy)
    dpi = ppm * 25.4
    ok_dpi = dpi + 1e-6 >= row["dpi_min"]
    if not ok_dpi:
        warnings.append(f"有效分辨率 {dpi:.0f} dpi，低于{row['process']}要求的 {row['dpi_min']} dpi，不够印")
    bleed_note = {"has_bleed": "设计稿已含出血，原样使用", "mirror": "设计稿未含出血，四边镜像延展出血",
                  "fit": f"比例不符，{FIT_MODES[fit]}后镜像延展出血"}[mode]
    return {"px": [W, H], "mode": mode, "bleed_note": bleed_note, "dpi": round(dpi, 1), "dpi_ok": ok_dpi,
            "aspect_diff": round(diff * 100, 2), "warnings": warnings}


def _cover_ppm(sx: float, sy: float) -> float:
    # cover: the image is scaled so the *shorter* side relative to the box fills it, so the box gets
    # min(sx, sy) source pixels per mm along both axes (the other axis is cropped).
    return min(sx, sy)


def build_bleed_image(img: Image.Image, row: dict, info: dict) -> Image.Image:
    """Return an image whose frame is exactly the bleed box (no resampling of the original pixels unless fitting)."""
    tw, th, b = row["w"], row["h"], row["bleed"]
    if info["mode"] == "has_bleed":
        if info["aspect_diff"] <= 2:
            return img
        return _fit(img, tw + 2 * b, th + 2 * b, row.get("fit", "cover"))
    if info["mode"] == "fit":
        img = _fit(img, tw, th, row.get("fit", "cover"))
    if b <= 0:
        return img
    ppm_x, ppm_y = img.width / tw, img.height / th
    px_x, px_y = max(1, round(b * ppm_x)), max(1, round(b * ppm_y))
    return mirror_extend(img, px_x, px_y)


def _fit(img: Image.Image, w_mm: float, h_mm: float, fit: str) -> Image.Image:
    W, H = img.size
    target = w_mm / h_mm
    if fit == "stretch":
        # keep the larger pixel count, stretch the other axis
        if W / H > target:
            return img.resize((W, max(1, round(W / target))), Image.LANCZOS)
        return img.resize((max(1, round(H * target)), H), Image.LANCZOS)
    if fit == "contain":
        if W / H > target:
            nh = round(W / target)
            canvas = Image.new(img.mode, (W, nh), "white")
            canvas.paste(img, (0, (nh - H) // 2))
        else:
            nw = round(H * target)
            canvas = Image.new(img.mode, (nw, H), "white")
            canvas.paste(img, ((nw - W) // 2, 0))
        return canvas
    # cover: centre crop
    if W / H > target:
        nw = round(H * target)
        x0 = (W - nw) // 2
        return img.crop((x0, 0, x0 + nw, H))
    nh = round(W / target)
    y0 = (H - nh) // 2
    return img.crop((0, y0, W, y0 + nh))


def mirror_extend(img: Image.Image, px_x: int, px_y: int) -> Image.Image:
    W, H = img.size
    px_x, px_y = min(px_x, W), min(px_y, H)
    out = Image.new(img.mode, (W + 2 * px_x, H + 2 * px_y))
    out.paste(img, (px_x, px_y))
    out.paste(ImageOps.mirror(img.crop((0, 0, px_x, H))), (0, px_y))
    out.paste(ImageOps.mirror(img.crop((W - px_x, 0, W, H))), (W + px_x, px_y))
    top = out.crop((0, px_y, out.width, 2 * px_y))
    out.paste(ImageOps.flip(top), (0, 0))
    bot = out.crop((0, px_y + H - px_y, out.width, px_y + H))
    out.paste(ImageOps.flip(bot), (0, px_y + H))
    return out


# ------------------------------------------------------------------ PDF
_FONT = None


def pdf_font() -> str:
    global _FONT
    if _FONT:
        return _FONT
    from reportlab.pdfbase import pdfmetrics

    from .fonts import font_path

    fp = font_path()
    try:
        if fp and fp[0].lower().endswith((".ttf", ".ttc")):
            from reportlab.pdfbase.ttfonts import TTFont

            pdfmetrics.registerFont(TTFont("FNCJK", fp[0], subfontIndex=fp[1]))
            _FONT = "FNCJK"
            return _FONT
    except Exception:  # noqa: BLE001
        pass
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _FONT = "STSong-Light"
    return _FONT


def slug_mm(row: dict) -> float:
    bw, bh = row["w"] + 2 * row["bleed"], row["h"] + 2 * row["bleed"]
    return round(max(20.0, min(60.0, 0.03 * max(bw, bh))), 1)


def page_scale(row: dict) -> int:
    s = slug_mm(row)
    big = max(row["w"] + 2 * row["bleed"], row["h"] + 2 * row["bleed"]) + 2 * s
    return 10 if big > PDF_LIMIT_MM else 1


def _jpeg(img: Image.Image, quality=90) -> io.BytesIO:
    buf = io.BytesIO()
    im = img if img.mode in ("RGB", "CMYK", "L") else img.convert("RGB")
    im.save(buf, "JPEG", quality=quality, subsampling=0 if max(im.size) < 6000 else 2, optimize=True, dpi=(72, 72))
    buf.seek(0)
    return buf


def make_pdf(row: dict, design: Image.Image | list[Image.Image], out_path: Path, info: dict) -> dict:
    """Write one print-ready PDF; returns what was written (for the report)."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, FloatObject, NameObject, NumberObject
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    fonts = pdf_font()
    designs = design if isinstance(design, list) else [design]
    if row["double"] and len(designs) == 1:
        designs = designs * 2
    if not row["double"]:
        designs = designs[:1]
    tw, th, b = row["w"], row["h"], row["bleed"]
    bw, bh = tw + 2 * b, th + 2 * b
    s = slug_mm(row)
    k = page_scale(row)
    U = MM / k  # user units per mm
    pw, ph = (bw + 2 * s) * U, (bh + 2 * s) * U
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw, ph))
    c.setTitle(row["file"][:-4])
    c.setAuthor("蜂鸟活动工作台")
    c.setSubject(f"{row['item_no']} {row['name']} 成品{tw}x{th}mm 出血{b}mm {row['material']}")
    c.setCreator("蜂鸟活动工作台 #29 设计稿一键出印刷文件")
    stamp = time.strftime("%Y-%m-%d %H:%M")
    for side_i, img in enumerate(designs):
        bimg = build_bleed_image(img, row, info)
        c.drawImage(ImageReader(_jpeg(bimg)), s * U, s * U, bw * U, bh * U)
        _marks(c, U, s, tw, th, b, k)
        side = ("正面", "背面")[side_i] if row["double"] else "单面"
        fs = s * 0.1  # mm
        segs = [f"{row['item_no']} {row['name']}", f"成品 {tw}×{th} mm", f"出血 {b} mm", f"材质 {row['material'] or '未注明'}",
                f"工艺 {row['process']}", f"数量 {row['qty']} 份", side,
                f"有效分辨率 {info['dpi']:.0f} dpi（{row['process']}要求 ≥{row['dpi_min']}）", f"出血处理：{info['bleed_note']}",
                f"比例 1:{k}" + ("（/UserUnit 10，按实际尺寸读取）" if k > 1 else ""), row["file"], f"生成 {stamp} 蜂鸟活动工作台"]
        c.setFillColorCMYK(0, 0, 0, 1)
        width = (tw + 2 * b + 2 * s - 6) * U
        lines = _pack(c, segs, fonts, fs * U, width)
        while len(lines) > 3 and fs > 1.2:
            fs *= 0.9
            lines = _pack(c, segs, fonts, fs * U, width)
        c.setFont(fonts, fs * U)
        y = s * 0.42 - fs
        for ln in lines[:4]:
            c.drawString(3 * U, y * U, ln)
            y -= fs * 1.2
        c.showPage()
    c.save()
    # page boxes
    reader = PdfReader(io.BytesIO(buf.getvalue()))
    writer = PdfWriter()
    for page in reader.pages:
        trim = [s + b, s + b, s + b + tw, s + b + th]
        bleed = [s, s, s + bw, s + bh]
        page[NameObject("/TrimBox")] = ArrayObject([FloatObject(round(v * U, 4)) for v in trim])
        page[NameObject("/BleedBox")] = ArrayObject([FloatObject(round(v * U, 4)) for v in bleed])
        page[NameObject("/CropBox")] = ArrayObject([FloatObject(0), FloatObject(0), FloatObject(round(pw, 4)), FloatObject(round(ph, 4))])
        if k > 1:
            page[NameObject("/UserUnit")] = NumberObject(k)
        writer.add_page(page)
    writer.add_metadata({"/Title": row["file"][:-4], "/Producer": "蜂鸟活动工作台 (reportlab + pypdf)"})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        writer.write(f)
    return {"file": out_path.name, "bytes": out_path.stat().st_size, "pages": len(designs), "scale": k, "slug_mm": s}


def _pack(c, segs, font_name, size, max_w):
    lines, cur = [], ""
    for sg in segs:
        cand = (cur + "  |  " + sg) if cur else sg
        if cur and c.stringWidth(cand, font_name, size) > max_w:
            lines.append(cur)
            cur = sg
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def _clip(c, text, font_name, size, max_w):
    if c.stringWidth(text, font_name, size) <= max_w:
        return text
    while text and c.stringWidth(text + "…", font_name, size) > max_w:
        text = text[:-1]
    return text + "…"


def _marks(c, U, s, tw, th, b, k):
    """Crop marks at the trim corners (outside the bleed), registration targets and a CMYK bar in the slug."""
    c.setStrokeColorCMYK(1, 1, 1, 1)  # registration colour
    lw_mm = 0.1 if k == 1 else 0.5
    c.setLineWidth(lw_mm * U)
    m = max(1.0, s * 0.06)
    gap = b + m  # start just outside the bleed
    L = s * 0.55 - m  # end at 0.45 × slug from the page edge; the text sits below that
    x0, y0, x1, y1 = s + b, s + b, s + b + tw, s + b + th
    for x, sx in ((x0, -1), (x1, 1)):
        for y, sy in ((y0, -1), (y1, 1)):
            # horizontal mark on the trim line y, vertical mark on the trim line x
            c.line((x + sx * gap) * U, y * U, (x + sx * (gap + L)) * U, y * U)
            c.line(x * U, (y + sy * gap) * U, x * U, (y + sy * (gap + L)) * U)
    # registration targets centred on each side in the slug
    r = s * 0.18
    cx, cy = s + b + tw / 2, s + b + th / 2
    W, H = tw + 2 * b + 2 * s, th + 2 * b + 2 * s
    for (px, py) in ((cx, H - s * 0.5), (s * 0.5, cy), (W - s * 0.5, cy)):  # bottom slug carries the text
        c.circle(px * U, py * U, r * U, stroke=1, fill=0)
        c.circle(px * U, py * U, r * 0.5 * U, stroke=1, fill=0)
        c.line((px - r * 1.4) * U, py * U, (px + r * 1.4) * U, py * U)
        c.line(px * U, (py - r * 1.4) * U, px * U, (py + r * 1.4) * U)
    # CMYK colour bar, top-left slug
    patch = max(0.5, min(s * 0.3, (tw / 2 - r * 2 - 4) / 12))
    bx, by = s + b + 2, H - s * 0.5 - patch / 2
    colours = [(1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1), (0.5, 0, 0, 0), (0, 0.5, 0, 0), (0, 0, 0.5, 0),
               (0, 0, 0, 0.5), (1, 1, 0, 0), (0, 1, 1, 0), (1, 0, 1, 0), (0, 0, 0, 0.2)]
    for i, col in enumerate(colours):
        c.setFillColorCMYK(*col)
        c.rect((bx + i * patch) * U, by * U, patch * U, patch * U, stroke=0, fill=1)


# ------------------------------------------------------------------ verification
def verify(pdf_path: Path, row: dict) -> dict:
    """Read the PDF back and check sizes, bleed, naming, pages, resolution and the slug text."""
    from pypdf import PdfReader

    rd = PdfReader(str(pdf_path))
    res = {"file": pdf_path.name, "checks": []}

    def chk(name, ok, detail):
        res["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    want_pages = 2 if row["double"] else 1
    chk("页数", len(rd.pages) == want_pages, f"{len(rd.pages)} 页（应 {want_pages}）")
    worst_trim = worst_bleed = 0.0
    dpis = []
    for page in rd.pages:
        uu = float(page.get("/UserUnit", 1))
        f = 25.4 / 72 * uu
        tb, bb = page.trimbox, page.bleedbox
        tw, th = (float(tb.right) - float(tb.left)) * f, (float(tb.top) - float(tb.bottom)) * f
        bw, bh = (float(bb.right) - float(bb.left)) * f, (float(bb.top) - float(bb.bottom)) * f
        worst_trim = max(worst_trim, abs(tw - row["w"]), abs(th - row["h"]))
        eb = [(bw - tw) / 2, (bh - th) / 2,
              (float(tb.left) - float(bb.left)) * f, (float(bb.top) - float(tb.top)) * f]
        worst_bleed = max([worst_bleed] + [abs(e - row["bleed"]) for e in eb])
        res.setdefault("trim_mm", [round(tw, 2), round(th, 2)])
        res.setdefault("bleed_mm", round(eb[0], 2))
        res.setdefault("user_unit", uu)
        mb = page.mediabox
        res.setdefault("media_mm", [round((float(mb.right) - float(mb.left)) * f, 1), round((float(mb.top) - float(mb.bottom)) * f, 1)])
        try:
            xo = page["/Resources"]["/XObject"]
            for key in xo:
                ob = xo[key].get_object()
                if ob.get("/Subtype") == "/Image":
                    dpis.append(min(float(ob["/Width"]) / (bw / 25.4), float(ob["/Height"]) / (bh / 25.4)))
        except KeyError:
            pass
    chk("成品尺寸（TrimBox）", worst_trim <= 0.1, f"{res.get('trim_mm')} mm，误差 {worst_trim:.3f} mm（允许 0.1）")
    chk("出血（BleedBox − TrimBox）", worst_bleed <= 0.1, f"每边 {res.get('bleed_mm')} mm，误差 {worst_bleed:.3f} mm")
    dpi = min(dpis) if dpis else 0
    res["dpi"] = round(dpi, 1)
    chk("分辨率", dpi + 0.5 >= row["dpi_min"], f"嵌入图像 {dpi:.0f} dpi（{row['process']}要求 ≥{row['dpi_min']}）")
    name_ok = NAME_RE.match(pdf_path.name) is not None and pdf_path.name == row["file"]
    chk("文件命名", name_ok, pdf_path.name)
    text = ""
    try:
        text = rd.pages[0].extract_text() or ""
    except Exception:  # noqa: BLE001
        pass
    flat = re.sub(r"\s", "", text)
    need = [row["item_no"], f"成品{row['w']}×{row['h']}mm", f"出血{row['bleed']}mm", row["process"]]
    miss = [n for n in need if re.sub(r"\s", "", n) not in flat]
    chk("版边标注（编号/尺寸/出血/工艺/材质）", not miss and (row["material"][:4].replace(" ", "") in flat or not row["material"]),
        "齐全" if not miss else "缺：" + "、".join(miss))
    res["ok"] = all(c["ok"] for c in res["checks"])
    return res


def preview_png(pdf_path: Path, width: int = 640) -> bytes:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    page = doc[0]
    w, _ = page.get_size()
    img = page.render(scale=width / w).to_pil()
    doc.close()
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def report_files(results: list[dict], out_dir: Path, title: str, elapsed: float | None = None) -> None:
    """校验报告.csv / 校验报告.html next to the PDFs."""
    with open(out_dir / "校验报告.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["文件", "物料编号", "名称", "成品(mm)", "读回 TrimBox(mm)", "出血(mm)", "读回出血(mm)", "工艺", "有效分辨率(dpi)",
                    "要求(dpi)", "出血处理", "比例", "页数", "结果", "问题"])
        for r in results:
            v, row = r["verify"], r["row"]
            w.writerow([v["file"], row["item_no"], row["name"], f"{row['w']}×{row['h']}", "×".join(map(str, v.get("trim_mm", []))),
                        row["bleed"], v.get("bleed_mm"), row["process"], v.get("dpi"), row["dpi_min"], r["info"]["bleed_note"],
                        f"1:{r['pdf']['scale']}", r["pdf"]["pages"], "通过" if v["ok"] else "不通过",
                        "；".join(c["name"] + "：" + c["detail"] for c in v["checks"] if not c["ok"]) or "—"])
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    ok = sum(r["verify"]["ok"] for r in results)
    rows = []
    for r in results:
        v, row = r["verify"], r["row"]
        cells = "".join(f'<td class="{"ok" if c["ok"] else "bad"}">{"✔" if c["ok"] else "✘"} {esc(c["detail"])}</td>' for c in v["checks"])
        rows.append(f"<tr><td><b>{esc(row['item_no'])}</b><br>{esc(row['name'])}</td><td>{esc(v['file'])}</td>"
                    f"<td>{row['w']}×{row['h']}<br>出血 {row['bleed']}</td><td>{esc(row['process'])}<br>{esc(row['material'])}</td>{cells}"
                    f"<td>{esc(r['info']['bleed_note'])}</td><td class=\"{'ok' if v['ok'] else 'bad'}\">{'通过' if v['ok'] else '不通过'}</td></tr>")
    heads = [c["name"] for c in results[0]["verify"]["checks"]] if results else []
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>校验报告 · {esc(title)}</title>
<style>body{{font:13px/1.5 "Microsoft YaHei","PingFang SC",sans-serif;margin:24px;color:#1f2937}}table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #d1d5db;padding:5px 7px;vertical-align:top}}th{{background:#ccfbf1}}.ok{{color:#166534}}.bad{{color:#b91c1c;font-weight:700}}</style>
<h2>印刷文件校验报告 · {esc(title)}</h2>
<p>生成 {time.strftime('%Y-%m-%d %H:%M:%S')}　共 {len(results)} 个文件，通过 <b>{ok}</b> 个{f'，总耗时 {elapsed:.1f} 秒' if elapsed else ''}。
所有数字由程序把生成的 PDF <b>重新读回</b>得到（pypdf 读 TrimBox/BleedBox/UserUnit 和嵌入图像像素），不是照抄尺寸表。</p>
<table><tr><th>物料</th><th>文件名</th><th>成品/出血(mm)</th><th>工艺/材质</th>{''.join(f'<th>{esc(h)}</th>' for h in heads)}<th>出血处理</th><th style="white-space:nowrap">结果</th></tr>
{''.join(rows)}</table>
<p style="color:#6b7280">本报告和 PDF 只保存在本机，设计稿不上传任何外部服务。</p></html>"""
    (out_dir / "校验报告.html").write_text(html, "utf-8")


# ------------------------------------------------------------------ jobs
def new_job(source: str, pid: str | None = None) -> dict:
    jid = time.strftime("J%Y%m%d-%H%M%S-") + hashlib.md5(str(time.time_ns()).encode()).hexdigest()[:4]
    d = JOBS / jid
    (d / "designs").mkdir(parents=True, exist_ok=True)
    (d / "out").mkdir(exist_ok=True)
    job = {"id": jid, "source": source, "pid": pid, "created": time.time(), "rows": [], "results": {}}
    save_job(job)
    return job


def job_dir(jid: str) -> Path:
    if not re.fullmatch(r"J[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", jid or ""):
        raise KeyError(jid)
    return JOBS / jid


def load_job(jid: str) -> dict:
    f = job_dir(jid) / "job.json"
    if not f.exists():
        raise KeyError(jid)
    return json.loads(f.read_text("utf-8"))


def save_job(job: dict) -> None:
    d = job_dir(job["id"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), "utf-8")


def match_design(row: dict, files: list[str]) -> str | None:
    """A design file belongs to a row when its name contains the 物料编号 (else the 名称)."""
    if row.get("design") and row["design"] in files:
        return row["design"]
    key = str(row["item_no"]).lower()
    fronts = sorted(files, key=lambda f: "背" in f)  # a "背面" file is the back side, never the front
    for f in fronts:
        if key in f.lower():
            return f
    nm = sanitize(row["name"]).lower()
    for f in files:
        if nm and nm in sanitize(Path(f).stem).lower():
            return f
    return None


def project_rows(pid: str) -> list[dict]:
    from . import store

    p = store.load(pid)
    rows = []
    names = {q.get("code"): q["name"].split("（")[0] for q in p.get("points", [])}
    bom_name = {g["item_no"]: g["name"] for g in p.get("bom", [])}
    for it in art.print_items(p):
        used = {names.get(c) for c in it.get("points", []) if names.get(c)}
        name = it["name"] if len(used) <= 1 else bom_name.get(it["item_no"], it["name"])
        rows.append(normalize_row({"item_no": it["item_no"], "name": name, "w": it["w"], "h": it["h"], "bleed": it["bleed"],
                                   "material": it["material"], "process": it["process"], "qty": it["qty"],
                                   "double": it["double"], "point_name": it["point_name"], "kind": it["kind"]}))
    return rows


def project_design(pid: str, row: dict) -> Path:
    """Print-resolution design for a project row: designer's upload if any, else the draft drawn at the process dpi."""
    from . import store

    p = store.load(pid)
    d = store.pdir(pid) / "art"
    d.mkdir(parents=True, exist_ok=True)
    ov = p.get("art_overrides", {}).get(row["item_no"])
    if ov and (d / ov).exists():
        return d / ov
    key = hashlib.md5(json.dumps([p["brief"], row["w"], row["h"], row.get("point_name"), row["process"]], ensure_ascii=False,
                                 sort_keys=True).encode()).hexdigest()[:8]
    f = d / f"print_{row['item_no']}_{key}.jpg"
    if not f.exists():
        img = art.render(row.get("kind", ""), row.get("point_name", row["name"]), (row["w"], row["h"]), p["brief"],
                         dpi=art.DPI_GEN[row["process"]])
        img.save(f, "JPEG", quality=92)
    return f


def design_path(job: dict, row: dict) -> Path | None:
    if job["source"] == "project":
        return project_design(job["pid"], row)
    if row.get("design_file"):
        f = job_dir(job["id"]) / "designs" / row["design_file"]
        return f if f.exists() else None
    return None


def expected_px(job: dict, row: dict) -> tuple[int, int] | None:
    """Design pixel size without drawing it (project drafts have a known dpi)."""
    if job["source"] == "project":
        from . import store

        p = store.load(job["pid"])
        if not p.get("art_overrides", {}).get(row["item_no"]):
            dpi = art.DPI_GEN[row["process"]]
            return max(8, round(row["w"] / 25.4 * dpi)), max(8, round(row["h"] / 25.4 * dpi))
    f = design_path(job, row)
    return image_size(f) if f else None


def generate_one(job: dict, row: dict, allow_low_dpi: bool = False) -> dict:
    t0 = time.perf_counter()
    row = normalize_row(row)
    f = design_path(job, row)
    if not f:
        return {"row": row, "ok": False, "error": "没有匹配到设计稿"}
    img = load_design(f, art.DPI_GEN[row["process"]], (row["w"] + 2 * row["bleed"], row["h"] + 2 * row["bleed"]))
    info = analyse(row, img.size)
    if not info["dpi_ok"] and not allow_low_dpi:
        return {"row": row, "ok": False, "info": info, "error": info["warnings"][-1] + "（勾选“允许低分辨率”可强制输出）"}
    imgs = [img]
    if row["double"] and job["source"] == "upload":
        back = next((x for x in (job_dir(job["id"]) / "designs").iterdir()
                     if row["item_no"].lower() in x.name.lower() and "背" in x.name), None)
        if back:
            imgs.append(load_design(back))
    out = job_dir(job["id"]) / "out" / row["file"]
    pdf = make_pdf(row, imgs, out, info)
    v = verify(out, row)
    res = {"row": row, "ok": v["ok"], "info": info, "pdf": pdf, "verify": v, "ms": round((time.perf_counter() - t0) * 1000)}
    job["results"][row["item_no"]] = res
    return res


def finish(job: dict, elapsed: float | None = None) -> dict:
    out = job_dir(job["id"]) / "out"
    results = [r for r in job["results"].values() if r.get("verify")]
    title = job.get("title") or job["id"]
    report_files(results, out, title, elapsed)
    import zipfile

    zp = out.parent / "印刷文件.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:
        for r in results:
            z.write(out / r["pdf"]["file"], r["pdf"]["file"])
        z.write(out / "校验报告.html", "校验报告.html")
        z.write(out / "校验报告.csv", "校验报告.csv")
    return {"files": len(results), "passed": sum(r["verify"]["ok"] for r in results), "zip": zp.name, "elapsed": elapsed}


def run_batch(rows: list[dict], designs: dict[str, Path], out_dir: Path, title: str) -> list[dict]:
    """Command-line / sample use: rows + {item_no: design path} -> PDFs + report in out_dir."""
    t0 = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for r in rows:
        row = normalize_row(r)
        img = load_design(designs[row["item_no"]])
        info = analyse(row, img.size)
        out = out_dir / row["file"]
        pdf = make_pdf(row, [img], out, info)
        results.append({"row": row, "info": info, "pdf": pdf, "verify": verify(out, row)})
    report_files(results, out_dir, title, time.perf_counter() - t0)
    return results
