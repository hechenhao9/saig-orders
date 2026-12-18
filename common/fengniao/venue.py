"""Venues: two built-in example venues, drawing a clean floor plan, and reading one back from an image.

Floor-plan recognition works on line drawings (CAD exports, hand-drawn plans scanned in black on white):
the thick outer wall gives the room, filled squares inside give columns, gaps in the wall give doors.
Real size comes from one known length (the room width, or two clicked points and a measured distance).
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw

from .fonts import font

SAMPLES = {
    "saig-hall": {
        "id": "saig-hall", "name": "SAIG 主会场（示例场地）", "width": 30000, "depth": 18000, "height": 5000,
        "doors": [
            {"wall": "S", "offset": 15000, "width": 2400, "main": True, "name": "主入口"},
            {"wall": "E", "offset": 4500, "width": 1500, "name": "安全出口"},
            {"wall": "W", "offset": 13500, "width": 1500, "name": "安全出口"},
        ],
        "columns": [{"x": x, "y": y, "w": 600, "h": 600} for x in (10000, 20000) for y in (6000, 12000)],
        "note": "演示用自拟场地：30m × 18m，层高 5m，4 根 600mm 方柱，南侧主入口。",
        "brief": "我们12月20日在SAIG主会场办「2026 江岸 AI 创新大赛开幕式」，来宾大约150人，主色科技蓝，要有科技感，"
                 "预算8万左右。需要签到区、拍照墙和茶歇，嘉宾从南门进场走红毯。",
    },
    "riverside-hall": {
        "id": "riverside-hall", "name": "滨江多功能厅（示例场地）", "width": 20000, "depth": 13000, "height": 4200,
        "doors": [
            {"wall": "E", "offset": 9800, "width": 1800, "main": True, "name": "主入口"},
            {"wall": "N", "offset": 3000, "width": 1200, "name": "后场通道"},
        ],
        "columns": [{"x": 10000, "y": 6500, "w": 500, "h": 500}],
        "note": "演示用自拟场地：20m × 13m，层高 4.2m，中间 1 根 500mm 柱，东侧主入口。",
        "brief": "下周六（12月27日）滨江多功能厅办公司年会答谢晚宴，60人左右，喜庆一点，中国红配金色，国潮风，"
                 "标题“蜂鸟创意 2027 新春答谢会”，预算5万以内，要签到拍照墙。",
    },
}


def draw_plan(v: dict, px_per_m: float = 40, labels: bool = True) -> Image.Image:
    """A clean architectural-style plan (black walls, filled columns, door swings) used as the plan input."""
    s = px_per_m / 1000.0
    m = 60
    W, D = int(v["width"] * s), int(v["depth"] * s)
    img = Image.new("RGB", (W + 2 * m, D + 2 * m + (40 if labels else 0)), "white")
    g = ImageDraw.Draw(img)
    t = max(6, int(240 * s))  # 240mm walls
    g.rectangle([m - t, m - t, m + W + t, m + D + t], fill="black")
    g.rectangle([m, m, m + W, m + D], fill="white")
    for d in v["doors"]:
        a, b = d["offset"] - d["width"] / 2, d["offset"] + d["width"] / 2
        if d["wall"] in ("N", "S"):
            y0 = m - t if d["wall"] == "N" else m + D
            g.rectangle([m + a * s, y0 - 1, m + b * s, y0 + t + 1], fill="white")
            r = (b - a) * s
            cy = m if d["wall"] == "N" else m + D
            if d["wall"] == "N":
                g.arc([m + a * s - r, cy - r, m + a * s + r, cy + r], 0, 90, fill=(150, 150, 150), width=2)
            else:
                g.arc([m + a * s - r, cy - r, m + a * s + r, cy + r], 270, 360, fill=(150, 150, 150), width=2)
        else:
            x0 = m - t if d["wall"] == "W" else m + W
            g.rectangle([x0 - 1, m + a * s, x0 + t + 1, m + b * s], fill="white")
            r = (b - a) * s
            cx = m if d["wall"] == "W" else m + W
            g.arc([cx - r, m + a * s - r, cx + r, m + a * s + r], 0 if d["wall"] == "W" else 90,
                  90 if d["wall"] == "W" else 180, fill=(150, 150, 150), width=2)
    for c in v.get("columns", []):
        g.rectangle([m + (c["x"] - c["w"] / 2) * s, m + (c["y"] - c["h"] / 2) * s,
                     m + (c["x"] + c["w"] / 2) * s, m + (c["y"] + c["h"] / 2) * s], fill="black")
    if labels:
        f = font(16)
        g.text((m, m + D + t + 10), f"{v['name']}  {v['width'] / 1000:g}m × {v['depth'] / 1000:g}m  层高 {v.get('height', 0) / 1000:g}m",
               fill="black", font=f)
    return img


def detect_plan(img_bytes: bytes, width_mm: float | None = None) -> dict:
    """Read room box, columns and door gaps from a black-on-white plan image.

    Returns pixel geometry plus, when width_mm is given, a venue in millimetres.
    """
    import cv2

    im = Image.open(io.BytesIO(img_bytes)).convert("L")
    scale_in = 1.0
    if max(im.size) > 2400:
        scale_in = 2400 / max(im.size)
        im = im.resize((int(im.width * scale_in), int(im.height * scale_in)))
    a = np.array(im)
    dark = (a < 110).astype(np.uint8)
    # walls: thick dark strokes; remove thin lines (text, door arcs, dimension lines) with an opening
    k = max(3, int(min(a.shape) / 160))
    thick = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, stats, cent = cv2.connectedComponentsWithStats(thick, 8)
    if n <= 1:
        raise ValueError("没有找到墙体：请用黑白线稿平面图（墙体为粗黑线）")
    # wall pieces are long (door gaps split the ring into several); columns are small blobs
    longest = max(max(stats[i, 2], stats[i, 3]) for i in range(1, n))
    def column_like(i):
        cw, ch, area = stats[i, 2], stats[i, 3], stats[i, 4]
        return max(cw, ch) < 0.08 * longest and area > 0.6 * cw * ch and 0.5 < cw / max(ch, 1) < 2

    wall_ids = [i for i in range(1, n) if not column_like(i) and max(stats[i, 2], stats[i, 3]) > 0.02 * longest]
    wall = np.isin(lab, wall_ids).astype(np.uint8)
    ys_, xs_ = np.where(wall > 0)
    x, y, w, h = xs_.min(), ys_.min(), xs_.max() - xs_.min() + 1, ys_.max() - ys_.min() + 1
    # seal door openings with a closing as wide as a quarter of the short side, then the room is the
    # enclosed white region containing the centre
    K = max(15, int(min(w, h) * 0.25)) | 1
    sealed = cv2.morphologyEx(wall, cv2.MORPH_CLOSE, np.ones((K, K), np.uint8))
    sealed = np.maximum(sealed, cv2.morphologyEx(wall, cv2.MORPH_CLOSE, np.ones((1, K), np.uint8)))
    sealed = np.maximum(sealed, cv2.morphologyEx(wall, cv2.MORPH_CLOSE, np.ones((K, 1), np.uint8)))
    holes = (1 - sealed).astype(np.uint8)
    hn, hlab, hst, _ = cv2.connectedComponentsWithStats(holes, 4)
    best, best_area = None, 0
    for i in range(1, hn):
        hx, hy, hw, hh, ar = hst[i]
        if hx == 0 or hy == 0 or hx + hw >= a.shape[1] or hy + hh >= a.shape[0]:
            continue  # outside
        if ar > best_area:
            best, best_area = i, ar
    if best is None:
        raise ValueError("墙体没有围合出房间：请检查平面图")
    ix0, iy0, iw, ih = hst[best, :4]
    ix1, iy1 = ix0 + iw, iy0 + ih
    thick_px = max(1, int(np.median([np.sum(wall[iy0 + ih // 3, max(ix0 - 200, 0):ix0]),
                                     np.sum(wall[iy0 + 2 * ih // 3, max(ix0 - 200, 0):ix0])])))
    columns = []
    for i in range(1, n):
        if i in wall_ids:
            continue
        cx_, cy_, cw, ch, area = stats[i]
        if cx_ > ix0 and cy_ > iy0 and cx_ + cw < ix1 and cy_ + ch < iy1 and area > 0.6 * cw * ch and 0.5 < cw / max(ch, 1) < 2:
            columns.append({"px": [int(cx_), int(cy_), int(cw), int(ch)]})
    # doors: where the sealing added wall right next to the room
    added = ((sealed > 0) & (wall == 0)).astype(np.uint8)
    doors = []
    pad = max(thick_px - 2, 1)
    for side in "NSWE":
        if side == "N":
            band = added[max(iy0 - pad, 0):iy0, ix0:ix1].max(axis=0) if iy0 > 0 else np.zeros(ix1 - ix0)
        elif side == "S":
            band = added[iy1:iy1 + pad, ix0:ix1].max(axis=0)
        elif side == "W":
            band = added[iy0:iy1, max(ix0 - pad, 0):ix0].max(axis=1)
        else:
            band = added[iy0:iy1, ix1:ix1 + pad].max(axis=1)
        idx = np.where(band > 0)[0]
        if not len(idx):
            continue
        for rr in np.split(idx, np.where(np.diff(idx) > 1)[0] + 1):
            if len(rr) >= max(2 * thick_px, 8):
                doors.append({"wall": side, "px": [int(rr[0]), int(rr[-1])]})
    room_px = [int(ix0), int(iy0), int(ix1 - ix0), int(iy1 - iy0)]
    out = {"room_px": [int(c / scale_in) for c in room_px], "wall_px": int(thick_px / scale_in),
           "columns_px": [[int(c / scale_in) for c in col["px"]] for col in columns],
           "doors_px": [{"wall": d["wall"], "px": [int(p / scale_in) for p in d["px"]]} for d in doors]}
    if width_mm:
        out["venue"] = to_venue(out, mm_per_px=float(width_mm) / out["room_px"][2])
    return out


def to_venue(det: dict, mm_per_px: float, name: str = "上传的平面图", height: int = 4500) -> dict:
    x0, y0, w, h = det["room_px"]
    r = lambda v: int(round(v * mm_per_px / 50.0) * 50)  # noqa: E731  snap to 50mm
    venue = {"name": name, "width": r(w), "depth": r(h), "height": height, "doors": [], "columns": [],
             "mm_per_px": mm_per_px, "plan_room_px": det["room_px"]}
    for c in det["columns_px"]:
        cx, cy, cw, ch = c
        venue["columns"].append({"x": r(cx + cw / 2 - x0), "y": r(cy + ch / 2 - y0), "w": r(cw), "h": r(ch)})
    best = None
    for d in det["doors_px"]:
        a, b = d["px"]
        door = {"wall": d["wall"], "offset": r((a + b) / 2), "width": r(b - a + 1), "name": "出入口"}
        venue["doors"].append(door)
        if best is None or door["width"] > best["width"]:
            best = door
    if best:
        best["main"] = True
        best["name"] = "主入口"
    return venue


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
