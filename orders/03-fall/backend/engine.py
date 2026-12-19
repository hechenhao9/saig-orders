"""#03 晕倒、跌倒识别 — engine.

Per person: YOLO11s-pose gives the box and 17 keypoints; a CLIP ViT-B/32 image embedding of the person crop
(+ CLIP zero-shot scores for lying / sitting / squatting / standing, + scale-free posture features from the
keypoints) goes into a logistic model trained on the public DeZan fall dataset (MIT). Output: probability
that the person is lying on the ground.

On a camera stream a person must stay "lying" for `hold_s` seconds (5 / 10 / 15, configurable) before an
alert is raised, so a quick squat or bending down to tie shoes never alarms. Alert = snapshot with every
head blurred, time, camera, zone, and how long the person has been down.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from saig import clip, vision  # noqa: E402

import posture  # noqa: E402

MODEL_FILE = HERE / "fall_model.json"
ZS_KEYS = ["lying", "sitting", "squatting", "standing"]
ZS_NAMES = {"lying": "躺/倒地", "sitting": "坐", "squatting": "蹲/跪", "standing": "站/走"}

DEFAULT_CFG = {
    "conf": 0.25,            # person detection confidence
    "threshold": 0.4,        # lying probability above which a person counts as down
    "hold_s": 10,            # must stay down this long before an alert (5 / 10 / 15)
    "zones": [],             # optional [{"name","pts"}]: only people whose ground point is inside count
    "blur_heads": True,      # blur every head in snapshots
    "track_px": 160,
}


def feature_vector(det: dict, emb: np.ndarray) -> list[float]:
    zs = clip.zero_shot(emb[None], ZS_KEYS)[0]
    return posture.features(det) + list(np.log(zs + 1e-6)) + list(emb)


_MODEL = None


def model() -> posture.Logistic:
    global _MODEL
    if _MODEL is None:
        _MODEL = posture.Logistic.from_json(json.loads(MODEL_FILE.read_text("utf-8")))
    return _MODEL


def crop(img: Image.Image, box, pad: float = 0.15) -> Image.Image:
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return img.crop((max(0, x1 - pad * w), max(0, y1 - pad * h), min(img.width, x2 + pad * w), min(img.height, y2 + pad * h)))


def head_box(det: dict):
    """Box around nose/eyes/ears keypoints; falls back to the top of the person box."""
    k = det.get("kpts") or []
    pts = [(p[0], p[1]) for p in k[:5] if p[2] >= 0.3]
    x1, y1, x2, y2 = det["box"]
    size = max(18.0, 0.28 * min(x2 - x1, y2 - y1) if len(pts) >= 2 else 0.3 * min(x2 - x1, y2 - y1))
    if pts:
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        if len(pts) >= 2:
            size = max(size, 1.6 * max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)))
    else:
        cx, cy = (x1 + x2) / 2, y1 + size / 2
    return [cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2]


def blur_heads(img: Image.Image, dets: list[dict]) -> Image.Image:
    out = img.convert("RGB").copy()
    for d in dets:
        b = [int(v) for v in head_box(d)]
        b = [max(0, b[0]), max(0, b[1]), min(out.width, b[2]), min(out.height, b[3])]
        if b[2] - b[0] < 2 or b[3] - b[1] < 2:
            continue
        region = out.crop(b)
        small = region.resize((max(1, region.width // 10), max(1, region.height // 10)), Image.BILINEAR)
        out.paste(small.resize(region.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(2)), b)
    return out


def why(det: dict, zs: np.ndarray) -> str:
    f = posture.features(det)
    top = ZS_KEYS[int(np.argmax(zs))]
    return f"外观最像“{ZS_NAMES[top]}”（{zs.max() * 100:.0f}%）；躯干倾斜约 {f[1] * 90:.0f}°"


def analyze(img: Image.Image, cfg: dict | None = None) -> dict:
    c = {**DEFAULT_CFG, **(cfg or {})}
    t0 = time.perf_counter()
    img = img.convert("RGB")
    dets, _ = vision.detect(img, classes=[0], conf=float(c["conf"]), model="yolo11s-pose.pt")
    zones = [z for z in c.get("zones") or [] if len(z.get("pts", [])) >= 3]
    people = []
    if dets:
        embs = clip.embed([crop(img, d["box"]) for d in dets])
        zs_all = clip.zero_shot(embs, ZS_KEYS)
        m = model()
        for d, e, zs in zip(dets, embs, zs_all):
            p = m.prob(feature_vector(d, e))
            g = vision.foot(d["box"])
            zone = next((z.get("name", "区域") for z in zones if vision.point_in_poly(g, z["pts"])), None)
            if zones and zone is None:
                continue
            people.append({"box": d["box"], "conf": d["conf"], "p_down": round(p, 3), "down": p >= float(c["threshold"]),
                           "posture": ZS_NAMES[ZS_KEYS[int(np.argmax(zs))]], "why": why(d, zs), "zone": zone or "",
                           "kpts": d.get("kpts")})
    ms = (time.perf_counter() - t0) * 1000
    return {"people": people, "n_down": sum(p["down"] for p in people), "ms": round(ms, 1), "size": img.size,
            "image": render(img, people, c), "note": "只判断姿态，不做人脸识别；画面中头部已打码；提示须人工复核。"}


def render(img: Image.Image, people: list[dict], cfg: dict, extra: dict | None = None) -> str:
    return vision.to_data_url(render_img(img, people, cfg, extra))


def render_img(img: Image.Image, people: list[dict], cfg: dict, extra: dict | None = None) -> Image.Image:
    vis = blur_heads(img, people) if cfg.get("blur_heads", True) else img.convert("RGB").copy()
    d = ImageDraw.Draw(vis, "RGBA")
    f = vision.font(max(14, vis.width // 55))
    lw = max(2, vis.width // 300)
    for z in cfg.get("zones") or []:
        if len(z.get("pts", [])) >= 3:
            d.polygon([tuple(p) for p in z["pts"]], fill=(59, 130, 246, 30), outline=(59, 130, 246, 255), width=lw)
    for p in people:
        col = (220, 38, 38) if p["down"] else (34, 197, 94)
        d.rectangle(p["box"], outline=col, width=lw + (2 if p["down"] else 0))
        held = (extra or {}).get(id(p))
        label = (f"倒地 {p['p_down'] * 100:.0f}%" if p["down"] else f"{p['posture']} {p['p_down'] * 100:.0f}%") + \
            (f" · 已 {held:.0f} 秒" if held is not None else "")
        tw = d.textlength(label, font=f)
        x, y = p["box"][0], max(0, p["box"][1] - f.size - 6)
        d.rectangle([x, y, x + tw + 8, y + f.size + 6], fill=col + (230,))
        d.text((x + 4, y + 2), label, font=f, fill=(255, 255, 255))
    return vis


class Watch:
    """Per-camera state: how long each tracked person has been down; one alert per fall."""

    def __init__(self, cfg: dict):
        self.cfg = {**DEFAULT_CFG, **cfg}
        self.tracker = vision.CentroidTracker(max_dist=float(self.cfg["track_px"]))
        self.down_since: dict[int, float] = {}
        self.last_down: dict[int, float] = {}
        self.alerted: set[int] = set()

    def step(self, img: Image.Image, t: float) -> dict:
        r = analyze(img, self.cfg)
        people = r["people"]
        tracked = self.tracker.update([vision.center(p["box"]) for p in people])
        alerts, held = [], {}
        cpts = [vision.center(p["box"]) for p in people]
        for tid, cur, _prev in tracked:
            p = people[cpts.index(cur)]
            if p["down"]:
                self.down_since.setdefault(tid, t)
                self.last_down[tid] = t
            elif tid in self.down_since and t - self.last_down.get(tid, t) > 2.5:
                # standing up again (allow one missed frame) resets the clock
                self.down_since.pop(tid, None)
                self.alerted.discard(tid)
            if tid in self.down_since:
                dur = t - self.down_since[tid]
                p["down_s"] = round(dur, 1)
                held[id(p)] = dur
                if dur >= float(self.cfg["hold_s"]) and tid not in self.alerted and p["down"]:
                    self.alerted.add(tid)
                    alerts.append({"kind": "疑似倒地", "box": p["box"], "zone": p["zone"], "down_s": round(dur, 1),
                                   "p_down": p["p_down"], "since": self.down_since[tid], "why": p["why"]})
        snap = render_img(img, people, self.cfg, held)
        r["image"] = vision.to_data_url(snap)
        r["alerts"] = alerts
        r["snapshot"] = snap if alerts else None
        return r


def warmup():
    blank = Image.new("RGB", (640, 480), (128, 128, 128))
    vision.detect(blank, classes=[0], model="yolo11s-pose.pt")
    clip.embed([blank])
    analyze(blank)
