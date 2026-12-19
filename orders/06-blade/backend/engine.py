"""#06 管制刀具类物品识别 — engine.

1) YOLO11s-pose finds people and wrists; for each visible wrist a square "hand window" (size from the
   person's height, pushed outward along the forearm) is cut out. Two scales per wrist.
2) YOLO11m (COCO) also proposes knife / scissors boxes at low confidence.
3) Every candidate window is embedded with CLIP ViT-B/32; a logistic model on the embedding + zero-shot
   scores (knife vs umbrella, selfie stick, baguette, fan, ruler, phone, bag, bottle, empty hand) +
   detector confidence gives the probability that a blade is shown.
The image score is the best window; the answer comes with that window enlarged.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from saig import clip, vision  # noqa: E402
from saig.linmodel import Logistic  # noqa: E402

ZS = ["knife", "umbrella", "stick", "bread", "fan", "ruler", "phone", "bag", "bottle", "empty_hand"]
ZS_NAMES = {"knife": "刀具", "umbrella": "收拢的雨伞", "stick": "自拍杆/棍", "bread": "长面包", "fan": "折扇",
            "ruler": "钢尺", "phone": "手机", "bag": "提包", "bottle": "瓶子", "empty_hand": "空手"}
MODEL_FILE = HERE / "blade_model.json"
DEFAULT_CFG = {"threshold": 0.6, "blur_heads": True}
LSH, RSH, LEL, REL, LWR, RWR = 5, 6, 7, 8, 9, 10


def hand_windows(img: Image.Image, people: list[dict]) -> list[dict]:
    out = []
    for p in people:
        k = p.get("kpts") or []
        x1, y1, x2, y2 = p["box"]
        ph = max(40.0, y2 - y1)
        for el, wr in ((LEL, LWR), (REL, RWR)):
            if len(k) < 17 or k[wr][2] < 0.25:
                continue
            wx, wy = k[wr][0], k[wr][1]
            dx, dy = (wx - k[el][0], wy - k[el][1]) if k[el][2] >= 0.25 else (0.0, 1.0)
            n = math.hypot(dx, dy) or 1.0
            for scale, push in ((0.45, 0.12), (0.7, 0.2)):
                s = max(48.0, scale * ph)
                cx, cy = wx + dx / n * push * ph, wy + dy / n * push * ph
                out.append({"box": [cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2], "src": "hand", "det": 0.0})
    return out


def det_windows(img: Image.Image) -> list[dict]:
    dets, _ = vision.detect(img, classes=[43, 76], conf=0.05, model="yolo11m.pt")
    out = []
    for d in dets:
        x1, y1, x2, y2 = d["box"]
        s = max(48.0, 1.6 * max(x2 - x1, y2 - y1))
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        out.append({"box": [cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2], "src": "det", "det": d["conf"]})
    return out


def clamp(b, W, H):
    return [max(0, b[0]), max(0, b[1]), min(W, b[2]), min(H, b[3])]


def candidates(img: Image.Image):
    people, _ = vision.detect(img, classes=[0], conf=0.25, model="yolo11s-pose.pt")
    wins = hand_windows(img, people) + det_windows(img)
    wins = [dict(w, box=clamp(w["box"], img.width, img.height)) for w in wins]
    wins = [w for w in wins if w["box"][2] - w["box"][0] >= 16 and w["box"][3] - w["box"][1] >= 16]
    return people, wins


def features(emb: np.ndarray, det_conf: float) -> list[float]:
    zs = clip.zero_shot(emb[None], ZS)[0]
    return list(np.log(zs + 1e-6)) + [det_conf] + list(emb)


_M = {}


def model() -> Logistic:
    if "m" not in _M:
        _M["m"] = Logistic.from_json(json.loads(MODEL_FILE.read_text("utf-8")))
    return _M["m"]


def blur_heads(img: Image.Image, people: list[dict]) -> Image.Image:
    out = img.convert("RGB").copy()
    for d in people:
        pts = [(p[0], p[1]) for p in (d.get("kpts") or [])[:5] if p[2] >= 0.3]
        x1, y1, x2, y2 = d["box"]
        s = max(16.0, 0.3 * min(x2 - x1, y2 - y1))
        if len(pts) >= 2:
            s = max(s, 1.6 * max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)))
        cx, cy = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else ((x1 + x2) / 2, y1 + s / 2)
        b = [int(v) for v in clamp([cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2], out.width, out.height)]
        if b[2] - b[0] > 2 and b[3] - b[1] > 2:
            r = out.crop(b)
            r = r.resize((max(1, r.width // 10), max(1, r.height // 10))).resize(r.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(2))
            out.paste(r, b)
    return out


def analyze(img: Image.Image, cfg: dict | None = None) -> dict:
    c = {**DEFAULT_CFG, **(cfg or {})}
    t0 = time.perf_counter()
    img = img.convert("RGB")
    people, wins = candidates(img)
    best = None
    if wins:
        embs = clip.embed([img.crop([int(v) for v in w["box"]]) for w in wins])
        zs_all = clip.zero_shot(embs, ZS)
        m = model()
        for w, e, zs in zip(wins, embs, zs_all):
            w["p"] = m.prob(features(e, w["det"]))
            top = int(np.argmax(zs))
            w["looks"] = ZS_NAMES[ZS[top]]
            w["looks_p"] = float(zs[top])
            w["knife_zs"] = float(zs[0])
        best = max(wins, key=lambda w: w["p"])
    ms = (time.perf_counter() - t0) * 1000
    hit = bool(best and best["p"] >= float(c["threshold"]))
    vis = blur_heads(img, people) if c["blur_heads"] else img.copy()
    zoom = None
    if best:
        d = ImageDraw.Draw(vis)
        lw = max(2, vis.width // 300)
        col = (220, 38, 38) if hit else (245, 158, 11)
        d.rectangle(best["box"], outline=col, width=lw + 1)
        f = vision.font(max(14, vis.width // 55))
        lab = f"{'疑似刀具' if hit else '最可疑处'} {best['p'] * 100:.0f}%"
        tw = d.textlength(lab, font=f)
        d.rectangle([best["box"][0], max(0, best["box"][1] - f.size - 6), best["box"][0] + tw + 8, max(f.size + 6, best["box"][1])], fill=col)
        d.text((best["box"][0] + 4, max(0, best["box"][1] - f.size - 4)), lab, font=f, fill=(255, 255, 255))
        z = img.crop([int(v) for v in best["box"]])
        zoom = z.resize((360, int(360 * z.height / max(1, z.width))), Image.LANCZOS)
    return {"blade": hit, "p": round(best["p"], 3) if best else 0.0, "ms": round(ms, 1), "people": len(people),
            "windows": len(wins), "image": vision.to_data_url(vis), "zoom": vision.to_data_url(zoom) if zoom else None,
            "box": best["box"] if best else None,
            "why": (f"放大处最像“{best['looks']}”（{best['looks_p'] * 100:.0f}%），刀具相似度 {best['knife_zs'] * 100:.0f}%"
                    + ("；检测器也框出刀具" if best["det"] > 0 else "")) if best else "画面里没有找到人手或可疑物",
            "note": "只找手中物品，不做人脸识别；头部已打码；结果须人工复核，不据此判定物品性质。"}


def warmup():
    blank = Image.new("RGB", (640, 480), (128, 128, 128))
    vision.detect(blank, classes=[0], model="yolo11s-pose.pt")
    vision.detect(blank, classes=[43], model="yolo11m.pt")
    clip.embed([blank])
    # then one real picture through the whole pipeline, so the first click pays for nothing (model sizes, text vectors, classifier)
    sample = next(iter(sorted((Path(__file__).resolve().parents[1] / "samples").rglob("*.jpg"))), None)
    if sample:
        img = Image.open(sample).convert("RGB")
        analyze(img)
