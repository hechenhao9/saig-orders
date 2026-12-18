"""Synthetic street-scene frames built from COCO128 public images.

Person / vehicle crops are cut from COCO128 (boxes from its labels) and pasted on a
procedurally drawn pedestrian street. This gives controllable image *sequences*
(people walking, gathering, a bike crossing) for demos and self-tests without any
real surveillance footage. Every generated frame carries a visible "合成示意" mark.
"""
from __future__ import annotations

import random
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .vision import ROOT, font

COCO = ROOT / "datasets" / "coco128"
W, H = 1280, 720


def _overlap(a, b) -> float:
    ax1, ay1, ax2, ay2 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx1, by1, bx2, by2 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw, ih = max(0, min(ax2, bx2) - max(ax1, bx1)), max(0, min(ay2, by2) - max(ay1, by1))
    return iw * ih / (a[2] * a[3] + 1e-9)


@lru_cache(maxsize=8)
def crops(cls: int = 0, min_h: int = 110, max_ratio: float = 0.95):
    """List of (PIL crop, w/h) for one COCO class, skipping tiny or edge-cut boxes."""
    out = []
    for lab in sorted((COCO / "labels" / "train2017").glob("*.txt")):
        img_path = COCO / "images" / "train2017" / (lab.stem + ".jpg")
        if not img_path.exists():
            continue
        img = None
        rows = [ln.split() for ln in lab.read_text().splitlines()]
        boxes = [[float(v) for v in r[1:5]] for r in rows]
        for k, p in enumerate(rows):
            if int(p[0]) != cls:
                continue
            if any(_overlap(boxes[k], b) > 0.02 for j, b in enumerate(boxes) if j != k and int(rows[j][0]) == 0):
                continue
            if img is None:
                img = Image.open(img_path).convert("RGB")
            iw, ih = img.size
            cx, cy, bw, bh = (float(v) for v in p[1:5])
            x1, y1 = (cx - bw / 2) * iw, (cy - bh / 2) * ih
            x2, y2 = (cx + bw / 2) * iw, (cy + bh / 2) * ih
            if y2 - y1 < min_h or x1 < 2 or y1 < 2 or x2 > iw - 2 or y2 > ih - 2:
                continue
            if cls == 0 and (x2 - x1) / (y2 - y1) > max_ratio:
                continue  # skip sitting/lying people for "standing" crowds
            out.append((img.crop((int(x1), int(y1), int(x2), int(y2))), img_path.name))
    return out


@lru_cache(maxsize=4)
def background(seed: int = 7) -> Image.Image:
    rnd = random.Random(seed)
    img = Image.new("RGB", (W, H), (150, 146, 138))
    d = ImageDraw.Draw(img)
    # facades at the top
    x = 0
    while x < W:
        bw = rnd.randint(140, 260)
        col = rnd.choice([(176, 120, 96), (198, 180, 150), (140, 150, 160), (186, 160, 130)])
        d.rectangle([x, 0, x + bw, 210], fill=col)
        for wx in range(x + 18, x + bw - 30, 46):
            d.rectangle([wx, 40, wx + 26, 90], fill=(70, 80, 95))
            d.rectangle([wx, 120, wx + 26, 170], fill=(70, 80, 95))
        x += bw + 6
    d.rectangle([0, 210, W, 230], fill=(110, 104, 96))
    # paving with perspective lines
    for i in range(0, 40):
        y = 230 + int((i / 40) ** 1.6 * (H - 230))
        d.line([0, y, W, y], fill=(138, 134, 127), width=1)
    for i in range(-20, 21):
        d.line([W / 2 + i * 30, 230, W / 2 + i * 120, H], fill=(138, 134, 127), width=1)
    arr = np.asarray(img).astype(np.int16)
    noise = np.random.default_rng(seed).integers(-6, 7, arr.shape[:2])[..., None]
    img = Image.fromarray(np.clip(arr + noise, 0, 255).astype(np.uint8))
    return img.filter(ImageFilter.GaussianBlur(0.6))


def height_at(y: float) -> float:
    """Apparent person height (px) for a foot point at row y (simple perspective)."""
    t = (y - 230) / (H - 230)
    return 70 + 150 * max(0.0, t)


def compose(agents: list[dict], seed: int = 7, mark: str = "合成示意 · COCO128 公开图片拼贴") -> Image.Image:
    """agents: {"kind": "person"/"car"/"bike", "idx": int, "x": foot x, "y": foot y, "scale": optional}."""
    img = background(seed).copy()
    pools = {"person": crops(0), "car": crops(2, min_h=60, max_ratio=9),
             "bike": crops(1, min_h=60, max_ratio=9), "moto": crops(3, min_h=60, max_ratio=9)}
    for a in sorted(agents, key=lambda a: a["y"]):
        pool = pools[a.get("kind", "person")]
        crop, _ = pool[a["idx"] % len(pool)]
        base_h = height_at(a["y"]) * a.get("scale", 1.0)
        if a.get("kind", "person") != "person":
            base_h *= 0.75
        s = base_h / crop.height
        c = crop.resize((max(1, int(crop.width * s)), max(1, int(crop.height * s))))
        img.paste(c, (int(a["x"] - c.width / 2), int(a["y"] - c.height)))
    d = ImageDraw.Draw(img)
    d.rectangle([W - 380, H - 34, W, H], fill=(0, 0, 0))
    d.text((W - 372, H - 30), mark, fill=(255, 255, 255), font=font(20))
    return img


def sources_used() -> list[str]:
    names = sorted({n for _, n in crops(0)} | {n for _, n in crops(2, min_h=60, max_ratio=9)}
                   | {n for _, n in crops(1, min_h=60, max_ratio=9)})
    return names


CROPS = ROOT / "datasets" / "coco_crops"
SCALE = {"person": 1.0, "car": 0.85, "bus": 1.45, "truck": 1.3, "bicycle": 0.68, "motorcycle": 0.72}


@lru_cache(maxsize=8)
def pool(kind: str) -> list[Image.Image]:
    """Clean COCO val2017 crops of one class (see tools/make_crops.py)."""
    files = sorted((CROPS / kind).glob("*.png"))
    return [Image.open(f).convert("RGB") for f in files]


def compose2(agents: list[dict], seed: int = 7, mark: str = "合成示意 · COCO 公开图片拼贴",
             bg: Image.Image | None = None) -> Image.Image:
    """Like compose() but with the COCO val crop pools. agent: kind, idx, x, y (ground point), flip."""
    img = (bg or background(seed)).copy()
    for a in sorted(agents, key=lambda a: a["y"]):
        p = pool(a.get("kind", "person"))
        crop = p[a["idx"] % len(p)]
        if a.get("flip"):
            crop = crop.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        base_h = height_at(a["y"]) * SCALE.get(a.get("kind", "person"), 1.0) * a.get("scale", 1.0)
        s = base_h / crop.height
        c = crop.resize((max(1, int(crop.width * s)), max(1, int(crop.height * s))))
        img.paste(c, (int(a["x"] - c.width / 2), int(a["y"] - c.height)))
    d = ImageDraw.Draw(img)
    d.rectangle([W - 380, H - 34, W, H], fill=(0, 0, 0))
    d.text((W - 372, H - 30), mark, fill=(255, 255, 255), font=font(20))
    return img
