"""Shared vision helpers for the public-safety orders (#01-#10).

Everything runs locally on CPU. Only object classes are used (person, car, bag ...);
there is no face recognition and no identity output anywhere in this package.
"""
from __future__ import annotations

import base64
import io
import math
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"

COCO_NAMES = {
    0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck",
    24: "backpack", 26: "handbag", 28: "suitcase", 25: "umbrella", 43: "knife",
}


@lru_cache(maxsize=4)
def load_model(name: str = "yolo11s.pt"):
    from ultralytics import YOLO

    try:  # torch imports these lazily on some first calls (~1 s); pay that at start-up instead
        import torch._dynamo  # noqa: F401
        import torch.distributed.tensor  # noqa: F401
    except Exception:
        pass
    path = MODELS / name
    model = YOLO(str(path))
    # warm up so the first real request is fast
    for shp in ((704, 960, 3), (960, 704, 3)):
        model.predict(np.zeros(shp, dtype=np.uint8), imgsz=shp[:2], verbose=False)
    return model


def detect(img: Image.Image, classes: list[int] | None = None, conf: float = 0.25,
           imgsz: int = 960, model: str = "yolo11s.pt") -> tuple[list[dict], float]:
    """Return (detections, milliseconds). Each detection: cls, name, conf, box[x1,y1,x2,y2]."""
    m = load_model(model)
    t0 = time.perf_counter()
    # letterbox into one of two fixed canvases so the CPU kernels are planned once (stable latency)
    W, H = (imgsz, imgsz * 3 // 4) if img.width >= img.height else (imgsz * 3 // 4, imgsz)
    W, H = W // 32 * 32, H // 32 * 32
    s = min(W / img.width, H / img.height)
    w, h = max(1, round(img.width * s)), max(1, round(img.height * s))
    canvas = Image.new("RGB", (W, H), (114, 114, 114))
    canvas.paste(img.convert("RGB").resize((w, h), Image.BILINEAR), (0, 0))
    arr = np.asarray(canvas)[:, :, ::-1]  # RGB -> BGR for ultralytics
    res = m.predict(arr, conf=conf, imgsz=(H, W), classes=classes, verbose=False)[0]
    ms = (time.perf_counter() - t0) * 1000
    out = []
    kp = res.keypoints.data.cpu().numpy() if getattr(res, "keypoints", None) is not None else None
    for i, b in enumerate(res.boxes):
        c = int(b.cls)
        x1, y1, x2, y2 = (min(float(v), lim) / s for v, lim in zip(b.xyxy[0], (w, h, w, h)))
        d = {"cls": c, "name": res.names.get(c, str(c)), "conf": round(float(b.conf), 3),
             "box": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]}
        if kp is not None:  # pose models: 17 COCO keypoints [x, y, visibility] in image pixels
            d["kpts"] = [[round(float(x) / s, 1), round(float(y) / s, 1), round(float(v), 3)] for x, y, v in kp[i]]
        out.append(d)
    return out, ms


def foot(box) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    return ((x1 + x2) / 2, y2)


def center(box) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    return ((x1 + x2) / 2, (y1 + y2) / 2)


def point_in_poly(pt, poly) -> bool:
    if not poly or len(poly) < 3:
        return True
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def poly_area(poly) -> float:
    if not poly or len(poly) < 3:
        return 0.0
    s = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def side_of_line(pt, line) -> float:
    (ax, ay), (bx, by) = line
    return (bx - ax) * (pt[1] - ay) - (by - ay) * (pt[0] - ax)


def segments_cross(p, q, line) -> bool:
    a, b = line
    s1, s2 = side_of_line(p, line), side_of_line(q, line)
    if s1 == 0 or s2 == 0 or (s1 > 0) == (s2 > 0):
        return False
    t1 = side_of_line(a, (p, q))
    t2 = side_of_line(b, (p, q))
    return (t1 > 0) != (t2 > 0)


class CentroidTracker:
    """Very small nearest-neighbour tracker for image sequences (no appearance, no identity)."""

    def __init__(self, max_dist: float = 120.0, max_missing: int = 2):
        self.max_dist = max_dist
        self.max_missing = max_missing
        self.next_id = 1
        self.tracks: dict[int, dict] = {}

    def update(self, points: list[tuple[float, float]]) -> list[tuple[int, tuple, tuple | None]]:
        """Return list of (track_id, current_point, previous_point_or_None)."""
        result = []
        unmatched = set(range(len(points)))
        pairs = []
        for tid, tr in self.tracks.items():
            pred = (tr["pt"][0] + tr.get("v", (0, 0))[0], tr["pt"][1] + tr.get("v", (0, 0))[1])
            for i, p in enumerate(points):
                d = math.dist(pred, p)
                if d <= self.max_dist:
                    pairs.append((d, tid, i))
        pairs.sort()
        used_t = set()
        for d, tid, i in pairs:
            if tid in used_t or i not in unmatched:
                continue
            used_t.add(tid)
            unmatched.discard(i)
            prev = self.tracks[tid]["pt"]
            v = (points[i][0] - prev[0], points[i][1] - prev[1])
            self.tracks[tid] = {"pt": points[i], "v": v, "missing": 0, "age": self.tracks[tid]["age"] + 1}
            result.append((tid, points[i], prev))
        for tid in list(self.tracks):
            if tid not in used_t:
                self.tracks[tid]["missing"] += 1
                if self.tracks[tid]["missing"] > self.max_missing:
                    del self.tracks[tid]
        for i in sorted(unmatched):
            tid = self.next_id
            self.next_id += 1
            self.tracks[tid] = {"pt": points[i], "v": (0, 0), "missing": 0, "age": 1}
            result.append((tid, points[i], None))
        return result


def heatmap(points, size, sigma: float | None = None, max_side: int = 240) -> np.ndarray:
    """Gaussian density of points, returned at reduced resolution as float array 0..1."""
    w, h = size
    scale = max_side / max(w, h)
    gw, gh = max(1, int(w * scale)), max(1, int(h * scale))
    grid = np.zeros((gh, gw), dtype=np.float32)
    if sigma is None:
        sigma = max(gw, gh) / 12  # wide kernel: area-level density, not per-person spots
    ys, xs = np.mgrid[0:gh, 0:gw]
    for x, y in points:
        cx, cy = x * scale, y * scale
        grid += np.exp(-((xs - cx) ** 2 + (ys - cy) ** 2) / (2 * sigma ** 2))
    if grid.max() > 0:
        grid /= grid.max()
    return grid


def colorize(grid: np.ndarray) -> Image.Image:
    """blue -> yellow -> red with alpha by value."""
    g = np.clip(grid, 0, 1)
    r = np.clip(2 * g, 0, 1)
    gg = np.clip(2 - 2 * g, 0, 1) * np.clip(2 * g, 0, 1)
    b = np.clip(1 - 2 * g, 0, 1)
    a = np.clip(g * 1.4, 0, 0.75)
    rgba = (np.stack([r, gg, b, a], axis=-1) * 255).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def font(size: int = 18):
    for cand in ["C:/Windows/Fonts/msyh.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/System/Library/Fonts/PingFang.ttc",
                 "DejaVuSans.ttf"]:
        try:
            return ImageFont.truetype(cand, size)
        except OSError:
            continue
    return ImageFont.load_default()


def to_data_url(img: Image.Image, fmt: str = "JPEG", quality: int = 85) -> str:
    buf = io.BytesIO()
    if fmt == "JPEG":
        img = img.convert("RGB")
        img.save(buf, fmt, quality=quality)
        mime = "image/jpeg"
    else:
        img.save(buf, fmt)
        mime = "image/png"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode()


def from_upload(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img.load()
    return img.convert("RGB")


def draw_boxes(img: Image.Image, dets, color_by=None, label=True) -> Image.Image:
    out = img.convert("RGB").copy()
    d = ImageDraw.Draw(out)
    f = font(max(12, out.width // 70))
    for det in dets:
        col = (color_by or (lambda _d: (0, 200, 255)))(det)
        d.rectangle(det["box"], outline=col, width=max(2, out.width // 400))
        if label:
            d.text((det["box"][0] + 2, det["box"][1] + 1), f'{det.get("label", det["name"])} {det["conf"]:.2f}',
                   fill=col, font=f)
    return out


def gaussian_blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Separable Gaussian blur in numpy (no SciPy needed)."""
    r = max(1, int(3 * sigma))
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * sigma ** 2))
    k /= k.sum()
    a = np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), 0, a)
    return np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), 1, a)


class LineCounter:
    """Counts entries/exits over a line with hysteresis.

    A track only changes side once its foot point is more than `margin` px from the line (and
    projects onto the segment), so jitter on the line is not counted, while a real U-turn back
    across the line is counted as one in and one out. "in" = left side of A->B (arrow in the UI).
    """

    def __init__(self, line, margin: float = 12.0):
        self.line = line
        self.margin = margin
        self.side: dict[int, int] = {}
        self.entered = 0
        self.left = 0

    def _side(self, p) -> int:
        (ax, ay), (bx, by) = self.line
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy or 1e-9
        t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2
        if t < -0.05 or t > 1.05:
            return 0
        d = side_of_line(p, self.line) / math.sqrt(L2)
        if abs(d) <= self.margin:
            return 0
        return 1 if d > 0 else -1

    def update(self, tracked: list[tuple[int, tuple, tuple | None]]) -> None:
        for tid, cur, _prev in tracked:
            s = self._side(cur)
            if s == 0:
                continue
            old = self.side.get(tid)
            if old is not None and old != s:
                if s > 0:
                    self.entered += 1
                else:
                    self.left += 1
            self.side[tid] = s
