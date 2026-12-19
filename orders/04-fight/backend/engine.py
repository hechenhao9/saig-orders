"""#04 打架斗殴识别 — engine.

The order processes images only. Every still is scored by a logistic model (train_still.py) on:
  * CLIP ViT-B/32 embedding + zero-shot scores (fighting / hugging / dancing / playing / normal) of the whole frame;
  * the same for the closest group of people (YOLO11n person boxes) and the group geometry (people, closeness, area).
Hard negatives in training: hugs, kisses, handshakes, sword/fencing performance, acrobatics, dancing, children playing.

On a series of stills from one camera: a conflict must score above the threshold on `confirm` consecutive stills; one
alert per event (cooldown), evidence = 5 stills before and 5 after the alert (heads blurred), with a time axis.
"""
from __future__ import annotations

import json
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from saig import clip, vision  # noqa: E402
from saig.linmodel import Logistic  # noqa: E402

ZS = ["fighting", "hugging", "dancing", "playing", "normal"]
ZS_NAMES = {"fighting": "打斗", "hugging": "拥抱", "dancing": "跳舞/表演", "playing": "打闹玩耍", "normal": "正常活动"}
MODEL_FILE = HERE / "fight_model.json"

DEFAULT_CFG = {
    "threshold": 0.5,     # conflict probability for one still
    "confirm": 2,         # consecutive stills above threshold before an alert
    "cooldown_s": 60,     # one alert per event
    "blur_heads": True,
    "evidence_each_side": 5,
}


def motion(frames: list[Image.Image]) -> list[float]:
    g = [np.asarray(f.convert("L").resize((96, 72), Image.BILINEAR), np.float32) / 255 for f in frames]
    if len(g) < 2:
        return [0.0, 0.0, 0.0, 0.0]
    d = [np.abs(b - a) for a, b in zip(g, g[1:])]
    m = np.array([x.mean() for x in d])
    frac = np.array([(x > 0.12).mean() for x in d])
    return [float(m.mean()) * 10, float(m.max()) * 10, float(m.std()) * 10, float(frac.mean())]


DET = {"model": "yolo11n.pt", "imgsz": 640, "conf": 0.3}


def people(img: Image.Image) -> list[list[float]]:
    dets, _ = vision.detect(img, classes=[0], conf=DET["conf"], imgsz=DET["imgsz"], model=DET["model"])
    return [d["box"] for d in dets]


def interaction(img: Image.Image, boxes: list[list[float]]):
    """Crop around the closest group of people (where a conflict would be) + group stats."""
    if not boxes:
        return img, [0.0, 0.0, 0.0]
    best, bscore = None, -1e9
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            wa, wb = a[2] - a[0], b[2] - b[0]
            ca, cb = ((a[0] + a[2]) / 2, (a[1] + a[3]) / 2), ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            dist = np.hypot(ca[0] - cb[0], ca[1] - cb[1]) / max(1.0, (wa + wb) / 2)
            if -dist > bscore:
                bscore, best = -dist, [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
    if best is None:  # one person
        best, bscore = boxes[0], -5.0
    x1, y1, x2, y2 = best
    w, h = x2 - x1, y2 - y1
    crop = img.crop((max(0, x1 - .15 * w), max(0, y1 - .15 * h), min(img.width, x2 + .15 * w), min(img.height, y2 + .15 * h)))
    area = w * h / (img.width * img.height)
    return crop, [float(len(boxes)), float(np.clip(-bscore, 0, 5)), float(area)]


def still_features(emb: np.ndarray) -> list[float]:
    zs = clip.zero_shot(emb[None], ZS)[0]
    return list(np.log(zs + 1e-6)) + list(emb)


def frame_parts(img: Image.Image):
    """Per-still work (done once per still on a stream): whole-frame and interaction-crop embeddings."""
    crop, g = interaction(img, people(img))
    e = clip.embed([img, crop])
    return e[0], e[1], g, crop


def _agg(E: np.ndarray) -> list[float]:
    zs = clip.zero_shot(E, ZS)
    m = E.mean(0)
    m = m / (np.linalg.norm(m) + 1e-9)
    return list(np.log(zs.mean(0) + 1e-6)) + [float(np.log(zs[:, 0].max() + 1e-6))] + list(m)


def window_features(frames: list[Image.Image], parts: list | None = None) -> list[float]:
    if parts is None:
        parts = [frame_parts(f) for f in frames]
    Ef = np.stack([p[0] for p in parts])
    Ec = np.stack([p[1] for p in parts])
    G = np.array([p[2] for p in parts])
    crops = [p[3] for p in parts]
    return (_agg(Ef) + _agg(Ec) + motion(frames) + motion([c.resize((96, 96)) for c in crops])
            + list(G.mean(0)) + [float(G[:, 1].min())])


_M: dict = {}


def models() -> dict:
    if not _M:
        d = json.loads(MODEL_FILE.read_text("utf-8"))
        _M["still"] = Logistic.from_json(d["still2"])
    return _M


def still_vector(parts) -> list[float]:
    ew, ec, g, _crop = parts
    return still_features(ew) + still_features(ec) + list(g)


def score_parts(parts) -> tuple[float, str]:
    ew, ec, g, _ = parts
    p = models()["still"].prob(still_vector(parts))
    zs = clip.zero_shot(np.stack([ew, ec]), ZS).mean(0)
    order = np.argsort(-zs)
    why = (f"画面最像“{ZS_NAMES[ZS[order[0]]]}”（{zs[order[0]] * 100:.0f}%），其次“{ZS_NAMES[ZS[order[1]]]}”"
           f"（{zs[order[1]] * 100:.0f}%）；画面中 {int(g[0])} 人" + ("，有人贴身接触" if g[0] >= 2 and g[1] < 1.2 else ""))
    return p, why


def explain(embs: np.ndarray, mot: list[float]) -> str:
    zs = clip.zero_shot(embs, ZS).mean(0)
    order = np.argsort(-zs)
    return (f"画面最像“{ZS_NAMES[ZS[order[0]]]}”（{zs[order[0]] * 100:.0f}%），其次“{ZS_NAMES[ZS[order[1]]]}”"
            f"（{zs[order[1]] * 100:.0f}%）；动作幅度 {mot[0]:.2f}")


def blur_heads(img: Image.Image) -> Image.Image:
    dets, _ = vision.detect(img, classes=[0], conf=0.25, model="yolo11s-pose.pt")
    out = img.convert("RGB").copy()
    for d in dets:
        pts = [(p[0], p[1]) for p in d["kpts"][:5] if p[2] >= 0.3]
        x1, y1, x2, y2 = d["box"]
        s = max(16.0, 0.3 * min(x2 - x1, y2 - y1))
        if len(pts) >= 2:
            s = max(s, 1.6 * max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)))
        cx, cy = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else ((x1 + x2) / 2, y1 + s / 2)
        b = [int(max(0, cx - s / 2)), int(max(0, cy - s / 2)), int(min(out.width, cx + s / 2)), int(min(out.height, cy + s / 2))]
        if b[2] - b[0] > 2 and b[3] - b[1] > 2:
            r = out.crop(b)
            r = r.resize((max(1, r.width // 10), max(1, r.height // 10))).resize(r.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(2))
            out.paste(r, b)
    return out


def analyze_still(img: Image.Image, cfg: dict | None = None) -> dict:
    c = {**DEFAULT_CFG, **(cfg or {})}
    t0 = time.perf_counter()
    img = img.convert("RGB")
    parts = frame_parts(img)
    p, why = score_parts(parts)
    ms = (time.perf_counter() - t0) * 1000
    vis = blur_heads(img) if c["blur_heads"] else img
    hit = p >= float(c["threshold"])
    return {"p_conflict": round(p, 3), "conflict": hit, "why": why,
            "scores": {ZS_NAMES[k]: round(float(v), 3) for k, v in zip(ZS, clip.zero_shot(parts[0][None], ZS)[0])},
            "ms": round(ms, 1), "image": vision.to_data_url(vis), "mode": "单张",
            "note": "不做人脸识别；截图头部打码；结果须人工复核。"}


class Watch:
    """Per-camera state across stills."""

    def __init__(self, cfg: dict | None = None):
        self.cfg = {**DEFAULT_CFG, **(cfg or {})}
        self.buf: deque = deque(maxlen=int(self.cfg["evidence_each_side"]) + 1)
        self.streak = 0
        self.last_alert = -1e18
        self.pending: list[dict] = []   # alerts still collecting "after" stills

    def step(self, img: Image.Image, t: float) -> dict:
        t0 = time.perf_counter()
        img = img.convert("RGB")
        parts = frame_parts(img)
        self.buf.append((t, img))
        fired, done = [], []
        p, why = score_parts(parts)
        self.streak = self.streak + 1 if p >= float(self.cfg["threshold"]) else 0
        if self.streak >= int(self.cfg["confirm"]) and t - self.last_alert >= float(self.cfg["cooldown_s"]):
            self.last_alert = t
            k = int(self.cfg["evidence_each_side"])
            before = list(self.buf)[-(k + 1):-1]
            ev = {"kind": "疑似打架斗殴", "t": t, "p": round(p, 3), "why": why, "before": before, "at": (t, img), "after": []}
            self.pending.append(ev)
            fired.append(ev)
        for ev in self.pending:
            if ev["t"] < t and len(ev["after"]) < int(self.cfg["evidence_each_side"]):
                ev["after"].append((t, img))
            if len(ev["after"]) >= int(self.cfg["evidence_each_side"]):
                done.append(ev)
        self.pending = [ev for ev in self.pending if ev not in done]
        ms = (time.perf_counter() - t0) * 1000
        return {"t": t, "p_conflict": round(p, 3), "why": why, "streak": self.streak,
                "alerts": fired, "evidence_ready": done, "ms": round(ms, 1)}

    def flush(self) -> list[dict]:
        """End of a clip: evidence packs that could not collect 5 'after' stills are closed as they are."""
        done, self.pending = self.pending, []
        return done


def evidence_strip(ev: dict, blur: bool = True, camera: str = "") -> Image.Image:
    """One image: 5 before + alert still + 5 after, with a time axis."""
    items = list(ev["before"]) + [ev["at"]] + list(ev["after"])
    tw, th = 300, 200
    W = tw * min(len(items), 6)
    rows = (len(items) + 5) // 6
    out = Image.new("RGB", (W, rows * (th + 30) + 60), (17, 24, 39))
    d = ImageDraw.Draw(out)
    f = vision.font(18)
    d.text((10, 12), f"疑似打架斗殴 · {camera} · 提示时刻 {ev['t']:.1f} 秒 · 冲突可能 {ev['p'] * 100:.0f}% · 辅助提示待人工复核",
           font=f, fill=(255, 255, 255))
    for i, (t, im) in enumerate(items):
        x, y = (i % 6) * tw, 50 + (i // 6) * (th + 30)
        im2 = (blur_heads(im) if blur else im).copy()
        im2.thumbnail((tw - 6, th))
        out.paste(im2, (x + 3, y))
        rel = t - ev["t"]
        col = (239, 68, 68) if rel == 0 else (203, 213, 225)
        d.text((x + 6, y + th + 4), ("提示时刻" if rel == 0 else f"{rel:+.1f} 秒"), font=vision.font(16), fill=col)
        if rel == 0:
            d.rectangle([x + 1, y - 2, x + tw - 2, y + th + 1], outline=(239, 68, 68), width=3)
    return out


def warmup():
    blank = Image.new("RGB", (640, 480), (128, 128, 128))
    clip.embed([blank])
    vision.detect(blank, classes=[0], model="yolo11s-pose.pt")
    # then one real picture through the whole pipeline, so the first click pays for nothing (model sizes, text vectors, classifier)
    sample = next(iter(sorted((Path(__file__).resolve().parents[1] / "samples").rglob("*.jpg"))), None)
    if sample:
        img = Image.open(sample).convert("RGB")
        analyze_still(img)
