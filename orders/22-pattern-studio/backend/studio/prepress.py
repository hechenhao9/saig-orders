# 基于 37chengshan/saig-22-laojie-pattern-studio engine/prepress.py（MIT，见 ../LICENSE-37chengshan-MIT.txt）改进：
# 改为矢量绘制（不再把整幅位图嵌入 PDF）、跨平台中文字体（common/moyi/fonts.py）、ReportLab 原生写 Trim/Bleed/Crop Box、
# 冰箱贴模切线用 CutContour 专色并叠印、用 pypdfium2 代替 PyMuPDF 做预览与位图 DPI 检查、增加字体嵌入与裁切线位置检查。
"""Print-ready PDFs for postcard / tote / fridge magnet, and a verifier that reads them back."""
from __future__ import annotations

import io
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .vec import PT, Art, draw_pdf, rrect_pts, to_cmyk

MM_PER_INCH = 25.4


@dataclass
class ProductSpec:
    key: str
    code: str
    name: str
    width_mm: float
    height_mm: float
    bleed_mm: float
    material: str
    craft: str
    qty: int
    note: str = ""
    die_cut_radius_mm: float = 0.0
    min_dpi: float = 300.0


PRODUCTS = [
    ProductSpec("postcard", "PC", "明信片", 148, 100, 3, "350g 哑粉纸（或 300g 艺术纸）", "四色印刷 · 单面覆哑膜 · 直角裁切", 500,
                "正面为图案，背面按印厂通用明信片版式（邮编格、邮票框）另出"),
    ProductSpec("tote", "TB", "帆布袋印面", 240, 280, 5, "12 安本白纯棉帆布袋（袋身按 380×420 mm 常规款计）", "热转印/直喷（全彩）；或丝网印（≤3 专色）", 200,
                "印面居中，上沿距袋口约 70 mm；出血 5 mm 供转印膜裁切余量"),
    ProductSpec("magnet", "FM", "冰箱贴", 70, 50, 3, "2–3 mm 亚克力 + 软磁贴（或马口铁）", "UV 彩印 · 按 CutContour 专色线 R4 圆角模切", 300,
                "模切线为专色 CutContour（叠印，不出墨），圆角 R4 mm", die_cut_radius_mm=4.0),
]
PRODUCT_BY_KEY = {p.key: p for p in PRODUCTS}

SLUG_SIDE, SLUG_TOP, SLUG_BOTTOM = 14.0, 14.0, 30.0
MARK_GAP, MARK_LEN = 2.0, 6.0


def _sanitize(t: str) -> str:
    t = re.sub(r"[\\/:*?\"<>|\s·]+", "", str(t or "").strip())
    return t[:24] or "未命名"


def pdf_filename(material_id: str, title: str, spec: ProductSpec) -> str:
    return f"{material_id}_{_sanitize(title)}_{spec.name}_{spec.width_mm:g}x{spec.height_mm:g}mm_出血{spec.bleed_mm:g}mm.pdf"


def geometry(spec: ProductSpec) -> dict:
    side = SLUG_SIDE
    bottom = SLUG_BOTTOM if spec.width_mm >= 120 else SLUG_BOTTOM + 8
    mw = spec.width_mm + 2 * spec.bleed_mm + 2 * side
    mh = spec.height_mm + 2 * spec.bleed_mm + SLUG_TOP + bottom
    bx, by = side, bottom  # bleed box lower-left (mm, PDF coords)
    return {"media": (0, 0, mw, mh), "bleed": (bx, by, bx + spec.width_mm + 2 * spec.bleed_mm, by + spec.height_mm + 2 * spec.bleed_mm),
            "trim": (bx + spec.bleed_mm, by + spec.bleed_mm, bx + spec.bleed_mm + spec.width_mm, by + spec.bleed_mm + spec.height_mm)}


def _marks(c, g, bleed):
    from reportlab.lib.colors import CMYKColor

    tx0, ty0, tx1, ty1 = [v * PT for v in g["trim"]]
    off, L = (bleed + MARK_GAP) * PT, MARK_LEN * PT
    c.saveState()
    c.setStrokeColor(CMYKColor(1, 1, 1, 1))  # registration: shows on every plate
    c.setLineWidth(0.25)
    for x, sx in ((tx0, -1), (tx1, 1)):
        for y, sy in ((ty0, -1), (ty1, 1)):
            c.line(x + sx * off, y, x + sx * (off + L), y)  # horizontal mark on the trim line
            c.line(x, y + sy * off, x, y + sy * (off + L))  # vertical mark
    # registration targets at the middle of each side
    r = 1.5 * 72 / 25.4
    for cx, cy in (((tx0 + tx1) / 2, ty1 + off + L * 0.6), ((tx0 + tx1) / 2, ty0 - off - L * 0.6),
                   (tx0 - off - L * 0.6, (ty0 + ty1) / 2), (tx1 + off + L * 0.6, (ty0 + ty1) / 2)):
        c.circle(cx, cy, r, stroke=1, fill=0)
        c.line(cx - r * 1.6, cy, cx + r * 1.6, cy)
        c.line(cx, cy - r * 1.6, cx, cy + r * 1.6)
    c.restoreState()


def _die_cut(c, g, radius):
    from reportlab.lib.colors import CMYKColorSep

    tx0, ty0, tx1, ty1 = g["trim"]
    pts = rrect_pts(tx0, ty0, tx1 - tx0, ty1 - ty0, radius)
    c.saveState()
    c.setStrokeColor(CMYKColorSep(0, 1, 0, 0, spotName="CutContour"))
    c.setStrokeOverprint(True)
    c.setLineWidth(0.25)
    p = c.beginPath()
    p.moveTo(pts[0][0] * PT, pts[0][1] * PT)
    for x, y in pts[1:]:
        p.lineTo(x * PT, y * PT)
    p.close()
    c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def build_pdf(art: Art, spec: ProductSpec, out_path: Path, *, material_id: str, title: str, set_name: str,
              origin_label: str, palette: dict, ai: bool = False) -> dict:
    """Vector print PDF: art fills the BleedBox, crop marks sit outside it, job info in the slug."""
    from reportlab.lib.colors import CMYKColor
    from reportlab.pdfgen import canvas

    from moyi import fonts

    g = geometry(spec)
    mw, mh = g["media"][2], g["media"][3]
    buf = io.BytesIO()
    # initialFontName: otherwise ReportLab declares an unused, non-embedded Helvetica on every page
    c = canvas.Canvas(buf, pagesize=(mw * PT, mh * PT), pageCompression=1, initialFontName=fonts.reportlab("print"))
    c.setTitle(f"{material_id} {title} {spec.name}")
    c.setAuthor("墨以文化")
    c.setSubject(f"{spec.name} 成品 {spec.width_mm:g}×{spec.height_mm:g} mm，出血 {spec.bleed_mm:g} mm；{origin_label}")
    c.setCreator("SAIG #22 老街文创图案设计助手")
    c.setKeywords("江岸老街; 文创; 印刷稿" + ("; AIGC; AI生成合成内容" if ai else ""))
    c.setCropBox(tuple(v * PT for v in g["media"]))
    c.setBleedBox(tuple(v * PT for v in g["bleed"]))
    c.setTrimBox(tuple(v * PT for v in g["trim"]))
    c.setArtBox(tuple(v * PT for v in g["trim"]))

    bx0, by0, bx1, by1 = g["bleed"]
    c.saveState()
    p = c.beginPath()
    p.rect(bx0 * PT, by0 * PT, (bx1 - bx0) * PT, (by1 - by0) * PT)
    c.clipPath(p, stroke=0, fill=0)
    draw_pdf(c, art, bx0, by1)
    c.restoreState()

    _marks(c, g, spec.bleed_mm)
    if spec.die_cut_radius_mm:
        _die_cut(c, g, spec.die_cut_radius_mm)

    # slug: job info (outside the bleed, not printed on the product)
    font = fonts.reportlab("print")
    lines = [
        f"{material_id} | {title} · {set_name} | {spec.name} 成品 {spec.width_mm:g}×{spec.height_mm:g} mm | 出血 四周 {spec.bleed_mm:g}mm | 1:1",
        f"材质：{spec.material} | 工艺：{spec.craft} | 数量：{spec.qty} 件",
        f"颜色：CMYK（未嵌 ICC，请按印厂设备打样校色） | 来源：{origin_label}"
        + (" | 模切：CutContour 专色线 R%g mm（叠印）" % spec.die_cut_radius_mm if spec.die_cut_radius_mm else ""),
    ]
    from reportlab.pdfbase.pdfmetrics import stringWidth

    avail = (mw - 2 * 4) * PT
    size = 6.5
    for ln in lines:
        while stringWidth(ln, font, size) > avail and size > 3.2:
            size -= 0.25
    c.setFillColor(CMYKColor(0, 0, 0, 1))
    c.setFont(font, size)
    y = (by0 - MARK_GAP - MARK_LEN - 4.5) * PT
    for ln in lines:
        c.drawString(4 * PT, y, ln)
        y -= size * 1.45
    # colour bar: process CMYK + this design's palette
    sw = 3.2 * PT
    x = 4 * PT
    yb = 2.2 * PT
    for col in [(1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)] + [to_cmyk(v) for v in palette.values()]:
        c.setFillColor(CMYKColor(*col))
        c.rect(x, yb, sw, sw, stroke=0, fill=1)
        x += sw + 0.8 * PT
    c.showPage()
    c.save()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(buf.getvalue())
    if ai:
        from moyi.aigc import build_gb45438_record, write_pdf_metadata

        write_pdf_metadata(out_path, build_gb45438_record(producer="墨以文化", model="SAIG-22-PatternStudio+外部AI生图",
                                                           reserved1=f"order=22;id={material_id}"))
    return {"material_id": material_id, "file": out_path.name, "bytes": out_path.stat().st_size, "spec": asdict(spec)}


# ------------------------------------------------------------------ verification
def _box_mm(box) -> tuple[float, float, float, float]:
    return tuple(round(float(v) / PT, 3) for v in (box[0], box[1], box[2], box[3]))


def _fonts_embedded(reader) -> tuple[list[str], list[str]]:
    ok, bad, seen = [], [], set()

    def walk(res):
        if not res:
            return
        res = res.get_object()
        fonts = res.get("/Font")
        if fonts:
            for _, f in fonts.get_object().items():
                f = f.get_object()
                name = str(f.get("/BaseFont", "?"))
                if name in seen:
                    continue
                seen.add(name)
                descs = [f] + [d.get_object() for d in f.get("/DescendantFonts", [])]
                emb = any(
                    k in d.get("/FontDescriptor", {}).get_object()
                    for d in descs if d.get("/FontDescriptor") is not None
                    for k in ("/FontFile", "/FontFile2", "/FontFile3")
                )
                (ok if emb else bad).append(name)
        xo = res.get("/XObject")
        if xo:
            for _, x in xo.get_object().items():
                x = x.get_object()
                if x.get("/Subtype") == "/Form":
                    walk(x.get("/Resources"))

    for pg in reader.pages:
        walk(pg.get("/Resources"))
    return ok, bad


def _raster_dpi(path: Path) -> list[dict]:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    out = []
    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[0]
        for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4):
            l, b, r, t = (obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos())
            pw, ph = obj.get_px_size()
            wmm, hmm = (r - l) / PT, (t - b) / PT
            if wmm <= 0 or hmm <= 0:
                continue
            out.append({"px": [pw, ph], "mm": [round(wmm, 1), round(hmm, 1)],
                        "dpi": round(min(pw / (wmm / MM_PER_INCH), ph / (hmm / MM_PER_INCH)), 1)})
    finally:
        pdf.close()
    return out


def _marks_outside_bleed(path: Path, g: dict, bleed: float) -> bool:
    """Render the page and check: crop marks are present beyond the bleed, and nothing is drawn in the gap next to it."""
    import numpy as np
    import pypdfium2 as pdfium

    dpi = 300
    pdf = pdfium.PdfDocument(str(path))
    try:
        img = np.asarray(pdf[0].render(scale=dpi / 72).to_pil().convert("L"))
    finally:
        pdf.close()
    H = img.shape[0]
    px = lambda mm: int(round(mm / MM_PER_INCH * dpi))  # noqa: E731
    tx0, ty0, tx1, ty1 = g["trim"]
    ok = True
    for (x, y, sx, sy) in ((tx0, ty0, -1, -1), (tx1, ty0, 1, -1), (tx0, ty1, -1, 1), (tx1, ty1, 1, 1)):
        # mark segment centre (horizontal mark lies on the trim line, starting bleed+gap away)
        mx = x + sx * (bleed + MARK_GAP + MARK_LEN / 2)
        r, cc = H - px(y), px(mx)
        has_mark = img[max(0, r - 2):r + 3, cc - 2:cc + 3].min() < 128
        gx = x + sx * (bleed + MARK_GAP / 2)  # inside the gap: must stay blank
        r2, c2 = H - px(y), px(gx)
        gap_clear = img[max(0, r2 - 2):r2 + 3, c2 - 1:c2 + 2].min() > 200
        ok = ok and has_mark and gap_clear
    return bool(ok)


def verify_pdf(path: str | Path, spec: ProductSpec, expect_ai: bool | None = None) -> dict[str, Any]:
    from pypdf import PdfReader

    from moyi.aigc import read_any

    p = Path(path)
    reader = PdfReader(str(p))
    pg = reader.pages[0]
    media, bleed, trim = _box_mm(pg.mediabox), _box_mm(pg.bleedbox), _box_mm(pg.trimbox)
    tw, th = trim[2] - trim[0], trim[3] - trim[1]
    margins = [trim[0] - bleed[0], trim[1] - bleed[1], bleed[2] - trim[2], bleed[3] - trim[3]]
    trim_ok = abs(tw - spec.width_mm) <= 0.05 and abs(th - spec.height_mm) <= 0.05
    bleed_ok = all(abs(m - spec.bleed_mm) <= 0.05 for m in margins)
    nest_ok = media[0] <= bleed[0] and media[1] <= bleed[1] and media[2] >= bleed[2] and media[3] >= bleed[3]
    slug_ok = min(bleed[0] - media[0], bleed[1] - media[1], media[2] - bleed[2], media[3] - bleed[3]) >= MARK_GAP + MARK_LEN
    g = {"trim": trim}
    marks_ok = _marks_outside_bleed(p, g, spec.bleed_mm)
    rasters = _raster_dpi(p)
    min_dpi = min((r["dpi"] for r in rasters), default=None)
    dpi_ok = min_dpi is None or min_dpi >= spec.min_dpi
    f_ok, f_bad = _fonts_embedded(reader)
    raw = p.read_bytes()
    cut_ok = (b"/CutContour" in raw) if spec.die_cut_radius_mm else True
    meta = read_any(p)
    ai_ok = True if expect_ai is None else (bool(meta.get("has_implicit_mark")) == bool(expect_ai))
    size_ok = p.stat().st_size < 3 * 1024 * 1024
    checks = {"成品尺寸": trim_ok, "四边出血": bleed_ok, "Box 嵌套": nest_ok, "裁切线在出血外": marks_ok and slug_ok,
              "≥300dpi": dpi_ok, "字体已嵌入": not f_bad, "模切专色线": cut_ok, "AIGC标识一致": ai_ok, "文件<3MB": size_ok}
    return {
        "file": p.name, "bytes": p.stat().st_size, "pages": len(reader.pages),
        "trim_mm": [round(tw, 2), round(th, 2)], "bleed_margins_mm": [round(m, 2) for m in margins],
        "media_mm": [round(media[2] - media[0], 2), round(media[3] - media[1], 2)],
        "rasters": rasters, "min_raster_dpi": min_dpi, "vector_only": not rasters,
        "fonts_embedded": f_ok, "fonts_not_embedded": f_bad, "aigc": bool(meta.get("has_implicit_mark")),
        "checks": checks, "all_passed": all(checks.values()),
    }


def render_png(pdf_path: str | Path, dpi: int = 110, crop: str | None = None):
    """Render page 1 to a PIL image. crop='trim' or 'bleed' returns only that box."""
    import pypdfium2 as pdfium
    from pypdf import PdfReader

    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        img = pdf[0].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        pdf.close()
    if crop:
        pg = PdfReader(str(pdf_path)).pages[0]
        box = _box_mm(pg.trimbox if crop == "trim" else pg.bleedbox)
        H = img.height
        k = dpi / MM_PER_INCH
        img = img.crop((round(box[0] * k), round(H - box[3] * k), round(box[2] * k), round(H - box[1] * k)))
    return img
