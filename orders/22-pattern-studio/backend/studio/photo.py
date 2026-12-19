"""Your own photo → three vector pattern sets (OpenCV contours, no raster in the print file).

  P1 木刻线稿  — two-tone woodcut: smoothed luminance threshold + edge lines, traced to vector paths
  P2 孔版套色  — 3 spot-colour risograph separation (luminance quantised into 3 layers, slight misregistration)
  P3 几何四方连续 — the photo's central square posterised to 2 tones, mirrored ×4 into a seamless repeat tile

The photo is only cropped (cover-fit, aspect kept) and traced — never stretched or redrawn — so a building in it keeps
its real proportions (红线：历史建筑表现尊重原貌).
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageOps

from .motifs import Ctx, fit_size, footer
from .vec import Art, mix, rrect_pts

SETS = [
    {"key": "P1", "name": "木刻线稿", "desc": "照片描摹成双色木刻线稿（矢量路径），保留原比例"},
    {"key": "P2", "name": "孔版套色", "desc": "按明暗分成 3 个专色层，叠印错版，孔版（Riso）质感"},
    {"key": "P3", "name": "几何四方连续", "desc": "取照片中心方块，双色化后四向镜像成无缝连续纹样"},
]

MAX_SIDE = 900  # working resolution for tracing; output is vector, so this only sets the detail level


def load(path_or_img) -> np.ndarray:
    im = path_or_img if isinstance(path_or_img, Image.Image) else Image.open(path_or_img)
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def cover_crop(img: np.ndarray, aspect: float) -> np.ndarray:
    """Centre-crop to width/height = aspect (no scaling of one axis only)."""
    h, w = img.shape[:2]
    if w / h > aspect:
        nw = int(round(h * aspect))
        x0 = (w - nw) // 2
        return img[:, x0:x0 + nw]
    nh = int(round(w / aspect))
    y0 = (h - nh) // 2
    return img[y0:y0 + nh]


def _gray(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)
    return cv2.bilateralFilter(g, 9, 60, 9)


def trace(mask: np.ndarray, sx: float, sy: float, ox=0.0, oy=0.0, eps_px=1.2, min_area=18.0) -> list:
    """Binary mask (255 = ink) → list of closed sub-paths in mm (even-odd keeps holes)."""
    cs, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        if abs(cv2.contourArea(c)) < min_area:
            continue
        a = cv2.approxPolyDP(c, eps_px, True).reshape(-1, 2)
        if len(a) >= 3:
            out.append([(ox + float(x) * sx, oy + float(y) * sy) for x, y in a])
    return out


def _clean(mask, k=3):
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, ker)
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, ker)


def _title_band(art, c: Ctx, th, pal, ink, paper, set_name, ai):
    """Bottom title band in the safe area (small products: a pill)."""
    name = th["badge"]
    if c.small:
        ns = fit_size(name, c.tw * 0.7, c.s * 0.13)
        bw, bh = c.tw * 0.78, ns * 1.6
        x, y = (c.W - bw) / 2, c.ty + c.th - (c.safe - c.b) - bh
        art.rrect(x, y, bw, bh, bh / 2, fill=paper)
        art.text(c.W / 2, y + bh * 0.68, name, ns, ink, anchor="c", bold=True)
        return
    band = c.s * 0.2
    y0 = c.H - c.b - band - (c.safe - c.b) * 0.6
    art.rect(0, y0, c.W, c.H - y0, fill=paper)
    art.line([(0, y0), (c.W, y0)], ink, max(0.35, c.s * 0.003))
    ns = fit_size(name, c.tw * 0.6, band * 0.42)
    art.text(c.safe, y0 + band * 0.5, name, ns, ink, bold=True)
    ks = max(2.2, c.s * 0.022)
    art.text(c.safe, y0 + band * 0.5 + ks * 1.9, th["en"], ks, pal["c1"], spacing=ks * 0.25)
    src = "素材：AI 生成参考图矢量化" if ai else "素材：自摄照片矢量化"
    art.text(c.W - c.safe, y0 + band * 0.5, src, ks, ink, anchor="r")
    footer(art, c, mix(ink, paper, 0.3), th, set_name)


def ai_badge(art, c: Ctx, ink="#1A1A1A", paper="#FFFFFF"):
    """Explicit AI label printed on the artwork (text ≥ 5% of the short side, GB 45438-2025 6.1)."""
    size = max(2.6, c.s * 0.055)
    from .vec import text_width

    w = text_width("AI生成", size) + size * 1.0
    h = size * 1.5
    x, y = c.safe, c.safe
    art.rrect(x, y, w, h, h * 0.2, fill=paper, stroke=ink, sw=0.3)
    art.text(x + w / 2, y + h * 0.72, "AI生成", size, ink, anchor="c", bold=True)


# ---------------------------------------------------------------- P1 woodcut
def design_p1(img, th, c: Ctx, ai=False) -> Art:
    pal = th["palette"]
    ink, paper = pal["ink"], pal["paper"]
    art = Art(c.W, c.H)
    art.rect(0, 0, c.W, c.H, fill=paper)
    crop = cover_crop(img, c.W / c.H)
    g = _gray(crop)
    h, w = g.shape
    # dark masses (woodcut black) + edge lines
    thr = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 9)
    dark = (g < np.percentile(g, 28)).astype(np.uint8) * 255
    edges = cv2.Canny(g, 60, 140)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    mask = cv2.bitwise_or(cv2.bitwise_and(thr, dark), edges)
    mask = _clean(mask, 3)
    sx, sy = c.W / w, c.H / h
    # paper-tone second colour: soft mid-tones as a flat tint
    mid = ((g > np.percentile(g, 28)) & (g < np.percentile(g, 55))).astype(np.uint8) * 255
    mid = _clean(mid, 5)
    art.path(trace(mid, sx, sy, eps_px=1.6, min_area=60), fill=mix(paper, pal["c2"], 0.55))
    art.path(trace(mask, sx, sy, eps_px=1.0, min_area=10), fill=ink)
    _title_band(art, c, th, pal, ink, paper, "木刻线稿", ai)
    if ai:
        ai_badge(art, c)
    return art


# ---------------------------------------------------------------- P2 risograph
def design_p2(img, th, c: Ctx, ai=False) -> Art:
    pal = th["palette"]
    paper = pal["paper"]
    art = Art(c.W, c.H)
    art.rect(0, 0, c.W, c.H, fill=paper)
    crop = cover_crop(img, c.W / c.H)
    g = _gray(crop)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    h, w = g.shape
    q1, q2, q3 = np.percentile(g, [22, 48, 72])
    sx, sy = c.W / w, c.H / h
    off = max(0.4, c.s * 0.004)  # misregistration, mm
    layers = [((g < q3), pal["c2"], (-off, 0)), ((g < q2), pal["c1"], (off, off * 0.6)), ((g < q1), pal["c3"], (0, 0))]
    for m, col, (dx, dy) in layers:
        mask = _clean(m.astype(np.uint8) * 255, 3)
        art.path(trace(mask, sx, sy, dx, dy, eps_px=1.3, min_area=25), fill=col)
    _title_band(art, c, th, pal, pal["ink"], paper, "孔版套色", ai)
    if ai:
        ai_badge(art, c)
    return art


# ---------------------------------------------------------------- P3 geometric repeat
def design_p3(img, th, c: Ctx, ai=False) -> Art:
    pal = th["palette"]
    art = Art(c.W, c.H)
    art.rect(0, 0, c.W, c.H, fill=pal["c3"])
    sq = cover_crop(img, 1.0)
    g = _gray(sq)
    g = cv2.resize(g, (240, 240), interpolation=cv2.INTER_AREA)
    mask = (g < np.median(g)).astype(np.uint8) * 255
    mask = _clean(mask, 5)
    T = c.s / (2.2 if c.small else 3.2)
    half = T / 2
    k = half / 240
    base = trace(mask, k, k, eps_px=1.2, min_area=20)
    mid = Art(half, half)
    mid.path(base, fill=pal["c2"])
    tile = Art(T, T)
    tile.rect(0, 0, T, T, fill=pal["c3"])
    for fx in (0, 1):
        for fy in (0, 1):
            subs = [[((T - x) if fx else x, (T - y) if fy else y) for x, y in s] for s in base]
            tile.path(subs, fill=pal["c2"])
    tile.circle(T / 2, T / 2, T * 0.06, fill=pal["c1"])
    for cx, cy in ((0, 0), (T, 0), (0, T), (T, T)):
        tile.circle(cx, cy, T * 0.06, fill=pal["c1"])
    art.define("tile", tile)
    cols, rows = int(c.W / T) + 2, int(c.H / T) + 2
    x0, y0 = (c.W - (cols - 1) * T) / 2, (c.H - (rows - 1) * T) / 2
    for i in range(cols):
        for j in range(rows):
            art.use("tile", x0 + i * T, y0 + j * T, scale=1.004)  # tiny overlap: no hairline seams
    # name plate
    name = th["badge"]
    if c.small:
        ns = fit_size(name, c.tw * 0.7, c.s * 0.13)
    else:
        ns = fit_size(name, c.tw * 0.6, c.s * 0.1)
    pw = min(max(c.tw * 0.5, len(name) * ns * 1.15 + ns * 1.4), c.tw * 0.86)
    ph = ns * 2.0 + (0 if c.small else ns * 0.7)
    px, py = (c.W - pw) / 2, (c.H - ph) / 2
    art.poly(rrect_pts(px - 1.2, py - 1.2, pw + 2.4, ph + 2.4, ph * 0.18), fill=pal["c2"])
    art.rrect(px, py, pw, ph, ph * 0.15, fill=pal["paper"])
    art.text(c.W / 2, py + ns * 1.38, name, ns, pal["ink"], anchor="c", bold=True)
    if not c.small:
        ks = ns * 0.24
        art.text(c.W / 2, py + ns * 1.38 + ks * 2.4, th["en"], ks, pal["c1"], anchor="c", spacing=ks * 0.3)
        fy = c.ty + c.th - (c.safe - c.b) * 0.7 - max(2.0, c.s * 0.022) * 1.6
        art.rect(0, fy, c.W, c.H - fy, fill=pal["c3"])
        art.line([(0, fy), (c.W, fy)], pal["c2"], 0.35)
        footer(art, c, mix(pal["paper"], pal["c3"], 0.2), th, "几何四方连续")
    if ai:
        ai_badge(art, c)
    return art


DESIGNERS = {"P1": design_p1, "P2": design_p2, "P3": design_p3}


def build(set_key: str, img: np.ndarray, th: dict, tw: float, th_mm: float, bleed: float, ai: bool = False) -> Art:
    return DESIGNERS[set_key](img, th, Ctx(tw, th_mm, bleed), ai=ai)
