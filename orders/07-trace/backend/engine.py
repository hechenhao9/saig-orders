"""#07 人与物跨摄像头轨迹溯源 — engine.

Index: every snapshot -> people (YOLO11m) embedded with the Youtu ReID model (head painted over: appearance only, no face)
and objects (suitcase / backpack / handbag / bicycle / e-bike / umbrella) embedded with CLIP ViT-B/32 + colour
histogram. Search: one chosen target -> cosine similarity against every target of the same kind in the other
cameras -> best hits per camera -> time-ordered trajectory on the floor plan. Confirming hits re-queries with
their average appearance (query expansion), which finds the angles the first query missed.
"""
from __future__ import annotations

import time

import numpy as np
from PIL import Image

from saig import clip, reid, vision

DET_MODEL = "yolo11m.pt"
PERSON = 0
OBJ = {28: "行李箱", 24: "双肩包", 26: "手提包", 1: "自行车", 3: "电动车/摩托", 25: "雨伞"}
KINDS = ["人", *OBJ.values()]


def hsv_hist(img: Image.Image, box, bins=(12, 3, 3)) -> np.ndarray:
    x1, y1, x2, y2 = [int(v) for v in box]
    a = np.asarray(img.crop((x1, y1, x2, y2)).convert("HSV").resize((32, 64)), np.float32).reshape(-1, 3)
    h, _ = np.histogramdd(a, bins=bins, range=((0, 256), (0, 256), (0, 256)))
    h = h.ravel()
    return (h / (h.sum() + 1e-6)).astype(np.float32)


def detect(img: Image.Image, min_h: float = 0.08):
    dets, _ = vision.detect(img, classes=[PERSON, *OBJ], conf=0.3, imgsz=640, model=DET_MODEL)
    H = img.height
    out = []
    for d in dets:
        x1, y1, x2, y2 = d["box"]
        if d["cls"] == PERSON and (y2 - y1) < H * min_h:
            continue  # too small to tell clothes apart
        if d["cls"] != PERSON and (x2 - x1) * (y2 - y1) < 24 * 24:
            continue
        out.append({"kind": "人" if d["cls"] == PERSON else OBJ[d["cls"]], "box": d["box"], "conf": d["conf"]})
    return out


def analyze(img: Image.Image) -> dict:
    t0 = time.perf_counter()
    img = img.convert("RGB")
    targets = detect(img)
    ppl = [t for t in targets if t["kind"] == "人"]
    objs = [t for t in targets if t["kind"] != "人"]
    if ppl:
        E = reid.embed([img.crop([int(v) for v in t["box"]]) for t in ppl])
        for t, e in zip(ppl, E):
            t["emb"] = e
            t["hist"] = hsv_hist(img, t["box"])
    if objs:
        E = clip.embed([img.crop([int(v) for v in t["box"]]) for t in objs])
        for t, e in zip(objs, E):
            t["emb"] = e / np.linalg.norm(e)
            t["hist"] = hsv_hist(img, t["box"])
    return {"targets": ppl + objs, "ms": round((time.perf_counter() - t0) * 1000), "w": img.width, "h": img.height}


def embed_query(img: Image.Image, box, kind: str) -> dict:
    img = img.convert("RGB")
    crop = img.crop([int(v) for v in box])
    if kind == "人":
        e = reid.embed([crop])[0]
    else:
        e = clip.embed([crop])[0]
        e = e / np.linalg.norm(e)
    return {"emb": e, "hist": hsv_hist(img, box), "kind": kind}


def similarity(q: dict, embs: np.ndarray, hists: np.ndarray) -> np.ndarray:
    """Appearance cosine (+ a little colour-histogram intersection for objects, whose CLIP vectors are generic)."""
    s = embs @ q["emb"]
    if q["kind"] != "人":
        inter = np.minimum(hists, q["hist"][None, :]).sum(1)
        s = 0.6 * s + 0.4 * inter
    return s


def trajectory(hits: list[dict], min_gap_s: float = 60) -> list[dict]:
    """Time-ordered stops: per camera keep the best hit, plus later re-visits separated by > min_gap_s."""
    hits = sorted(hits, key=lambda h: h["ts"])
    stops: list[dict] = []
    for h in hits:
        if stops and stops[-1]["camera"] == h["camera"] and h["ts"] - stops[-1]["ts_last"] <= min_gap_s:
            s = stops[-1]
            s["ts_last"] = h["ts"]
            s["n"] += 1
            if h["sim"] > s["sim"]:
                s.update({k: h[k] for k in ("target", "image", "sim", "box")})
            continue
        stops.append({**h, "ts_last": h["ts"], "n": 1})
    return stops
