"""#08 特殊装束与遮面提示 — engine.

Only two narrow situations are flagged for a human to look at; everyday costume (汉服、cosplay、帽子口罩、墨镜、头盔)
is explicitly modelled as "normal" so it is not flagged.

1) YOLO11s-pose finds each person and the head keypoints; YOLO11m finds carried objects (suitcase / backpack /
   handbag). Chinese-CLIP (OFA-Sys chinese-clip-vit-base-patch16, MIT; INT8 ONNX) embeds the head crop, the person
   crop and the whole picture.
2) Two few-shot linear probes on those embeddings (probe.py, weights in cover_model.json) score 全脸遮挡 and
   超大件包裹. Chinese text prompts ("戴着全脸面具…" versus 19 normal looks) are kept to say in words what the
   picture resembles, and are the fallback when no probe file exists.
3) 持续停留: a single frame is only a *candidate*. A prompt needs the same situation at the same camera in two
   frames 1–30 s apart whose person-colour histograms agree (similarity >= 0.75) — see Tracker.

No face recognition and no identity: only the head *covering* is classified, the face region is pixelated in every
picture the system shows or stores.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from saig import cnclip, vision

import probe

COVER_POS = ["戴着黑色头套只露出眼睛的人", "戴着全脸面具遮住整张脸的人", "用头巾和围巾把整张脸裹起来的人", "戴着恐怖面具的人"]
COVER_NEG = ["露出脸的普通行人", "戴医用口罩的人", "戴帽子和口罩的人", "戴墨镜的人", "戴摩托车头盔的骑手", "戴鸭舌帽的人",
             "穿汉服戴发簪发饰的人", "cosplay 动漫角色造型和假发的人", "人的后脑勺和头发", "戴围巾的人", "化妆的人脸"]
BIG_POS = ["扛着巨大编织袋的人", "抱着很大的纸箱的人", "背着比人还大的包裹的人", "拖着超大的不明包裹的人"]
BIG_NEG = ["背着普通双肩包的人", "拉着普通行李箱的人", "拎着手提包的人", "空手走路的人", "推着婴儿车的人", "提着购物袋的人",
           "推着自行车的人", "撑着雨伞的人"]
DEFAULT_CFG = {"cover_threshold": 0.5, "big_threshold": 0.5, "min_gap_s": 1, "max_gap_s": 30, "color_sim": 0.75}
KIND_COVER, KIND_BIG = "全脸遮挡", "超大件包裹"
BAG_CLS = {24: "双肩包", 26: "手提包", 28: "行李箱"}

MODEL = Path(__file__).resolve().parents[1] / "cover_model.json"

_T: dict = {}
_T_LOCK = threading.Lock()
_M: dict = {}


def _model() -> dict | None:
    if "m" not in _M:
        _M["m"] = probe.load(MODEL)
    return _M["m"]


def _texts():
    with _T_LOCK:  # requests arrive on several threads; build the text vectors exactly once
        if not _T:
            for k, v in (("cp", COVER_POS), ("cn", COVER_NEG), ("bp", BIG_POS), ("bn", BIG_NEG)):
                e = cnclip.embed_texts(v)
                _T[k] = e / np.linalg.norm(e, axis=1, keepdims=True)
    return _T


def zs(emb: np.ndarray, pos: np.ndarray, neg: np.ndarray, scale: float = 100.0) -> tuple[float, int]:
    """Probability mass on the positive descriptions (softmax over pos + neg), and the best-matching index."""
    e = emb / (np.linalg.norm(emb) + 1e-9)
    s = np.concatenate([pos, neg]) @ e * scale
    p = np.exp(s - s.max())
    p /= p.sum()
    return float(p[:len(pos)].sum()), int(np.argmax(p))


def head_box(person: dict) -> list[float]:
    x1, y1, x2, y2 = person["box"]
    h = max(20.0, y2 - y1)
    k = person.get("kpts") or []
    pts = [(p[0], p[1]) for p in k[:5] if p[2] >= 0.3]
    s = 0.24 * h
    if len(pts) >= 2:
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        span = max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts))
        s = max(s * 0.7, 2.2 * span)
    else:
        cx, cy = (x1 + x2) / 2, y1 + 0.11 * h
    return [cx - s / 2, cy - s * 0.55, cx + s / 2, cy + s * 0.45]


def clamp(b, W, H):
    return [max(0.0, b[0]), max(0.0, b[1]), min(float(W), b[2]), min(float(H), b[3])]


def color_hist(img: Image.Image, box) -> np.ndarray:
    c = img.crop([int(v) for v in box]).convert("HSV").resize((48, 96))
    a = np.asarray(c).reshape(-1, 3).astype(np.int32)
    idx = (a[:, 0] * 12 // 256) * 9 + (a[:, 1] * 3 // 256) * 3 + (a[:, 2] * 3 // 256)
    h = np.bincount(idx, minlength=108).astype(np.float32)
    return h / max(1.0, h.sum())


def hist_sim(a, b) -> float:
    return float(np.minimum(np.asarray(a), np.asarray(b)).sum())


def pixelate(img: Image.Image, box) -> Image.Image:
    b = [int(v) for v in clamp(box, img.width, img.height)]
    if b[2] - b[0] > 2 and b[3] - b[1] > 2:
        r = img.crop(b)
        r = r.resize((max(1, r.width // 10), max(1, r.height // 10))).resize(r.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(2))
        img.paste(r, b)
    return img


def features(img: Image.Image) -> dict:
    """Detection and CLIP features of one picture (the slow part; reused by the probe training and the self-test)."""
    img = img.convert("RGB")
    W, H = img.size
    people, _ = vision.detect(img, classes=[0], conf=0.3, model="yolo11s-pose.pt")
    people = [p for p in people if (p["box"][3] - p["box"][1]) >= 0.08 * H]
    bags, _ = vision.detect(img, classes=list(BAG_CLS), conf=0.2, model="yolo11m.pt") if people else ([], 0)
    heads = [clamp(head_box(p), W, H) for p in people]
    crops = [img.crop([int(v) for v in b]) for b in heads] + [img.crop([int(v) for v in p["box"]]) for p in people]
    E = cnclip.embed_images(crops + [img])
    n = len(people)
    return {"people": people, "bags": bags, "heads": heads, "head_emb": E[:n], "body_emb": E[n:2 * n], "full_emb": E[-1],
            "hists": [color_hist(img, p["box"]).tolist() for p in people], "w": W, "h": H}


def largest(f: dict) -> dict:
    """Feature triple of the largest person (the whole picture stands in when nobody is found): one training row."""
    if not f["people"]:
        return {"head": f["full_emb"], "body": f["full_emb"], "full": f["full_emb"]}
    i = int(np.argmax([(p["box"][2] - p["box"][0]) * (p["box"][3] - p["box"][1]) for p in f["people"]]))
    return {"head": f["head_emb"][i], "body": f["body_emb"][i], "full": f["full_emb"]}


def decide(f: dict, cfg: dict | None = None, model: dict | None = None) -> dict:
    """Scores and kinds for every person. model: probe weights (default: cover_model.json; zero-shot if absent)."""
    c = {**DEFAULT_CFG, **(cfg or {})}
    model = model if model is not None else _model()
    T = _texts()
    out = []
    for i, p in enumerate(f["people"]):
        head, body = f["head_emb"][i], f["body_emb"][i]
        zc, ci = zs(head, T["cp"], T["cn"])
        zb, bi = zs(body, T["bp"], T["bn"])
        if model:
            pc = probe.score(model[KIND_COVER], probe.vector(KIND_COVER, head, body, f["full_emb"]))
            pb = probe.score(model[KIND_BIG], probe.vector(KIND_BIG, head, body, f["full_emb"]))
        else:
            pc, pb = zc, zb
        x1, y1, x2, y2 = p["box"]
        ph = y2 - y1
        carried = None
        for b in f["bags"]:
            bx1, by1, bx2, by2 = b["box"]
            if bx2 < x1 - 0.3 * (x2 - x1) or bx1 > x2 + 0.3 * (x2 - x1) or by2 < y1 or by1 > y2 + 0.1 * ph:
                continue
            rel = (by2 - by1) / max(1.0, ph)
            if carried is None or rel > carried["rel"]:
                carried = {"type": BAG_CLS[b["cls"]], "rel": round(rel, 2), "box": b["box"]}
        kinds = [k for k, v, t in ((KIND_COVER, pc, c["cover_threshold"]), (KIND_BIG, pb, c["big_threshold"])) if v >= t]
        out.append({"box": p["box"], "head": f["heads"][i], "cover_p": round(pc, 3), "big_p": round(pb, 3), "kinds": kinds,
                    "looks_head": (COVER_POS + COVER_NEG)[ci], "looks_body": (BIG_POS + BIG_NEG)[bi], "carried": carried,
                    "hist": f["hists"][i]})
    return {"people": out, "w": f["w"], "h": f["h"]}


def analyze(img: Image.Image, cfg: dict | None = None) -> dict:
    t0 = time.perf_counter()
    r = decide(features(img), cfg)
    r["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return r


def render(img: Image.Image, r: dict, confirmed: set[int] | None = None) -> Image.Image:
    """Annotated picture with every head pixelated; candidates amber, confirmed prompts red."""
    vis = img.convert("RGB").copy()
    for p in r["people"]:
        pixelate(vis, p["head"])
    d = ImageDraw.Draw(vis)
    lw = max(2, vis.width // 320)
    f = vision.font(max(13, vis.width // 60))
    for i, p in enumerate(r["people"]):
        if not p["kinds"]:
            d.rectangle(p["box"], outline=(148, 163, 184), width=1)
            continue
        col = (220, 38, 38) if confirmed and i in confirmed else (245, 158, 11)
        d.rectangle(p["box"], outline=col, width=lw + 1)
        if KIND_COVER in p["kinds"]:
            d.rectangle(p["head"], outline=col, width=lw)
        if p.get("carried") and KIND_BIG in p["kinds"]:
            d.rectangle(p["carried"]["box"], outline=col, width=lw)
        lab = "、".join(p["kinds"]) + ("" if confirmed and i in confirmed else "（候选）")
        tw = d.textlength(lab, font=f)
        y = max(0, p["box"][1] - f.size - 6)
        d.rectangle([p["box"][0], y, p["box"][0] + tw + 8, y + f.size + 6], fill=col)
        d.text((p["box"][0] + 4, y + 2), lab, font=f, fill=(255, 255, 255))
    return vis


def zoom(img: Image.Image, p: dict) -> Image.Image:
    """Enlarged person crop for review, head pixelated."""
    x1, y1, x2, y2 = p["box"]
    pad = 0.08 * (y2 - y1)
    b = clamp([x1 - pad, y1 - pad, x2 + pad, y2 + pad], img.width, img.height)
    z = pixelate(img.convert("RGB").copy(), p["head"]).crop([int(v) for v in b])
    return z.resize((max(1, int(300 * z.width / max(1, z.height))), 300), Image.LANCZOS)


def match_previous(p: dict, kind: str, ts: float, prev: list[dict], cfg: dict | None = None) -> dict | None:
    """Same camera, same kind, 1–30 s earlier, colours agree -> that earlier candidate (the prompt is confirmed)."""
    c = {**DEFAULT_CFG, **(cfg or {})}
    best = None
    for q in prev:
        dt = ts - q["ts"]
        if q["kind"] != kind or not (c["min_gap_s"] <= dt <= c["max_gap_s"]):
            continue
        s = hist_sim(p["hist"], q["hist"])
        if s >= c["color_sim"] and (best is None or s > best["sim"]):
            best = {**q, "sim": round(s, 3), "dt": round(dt, 1)}
    return best


def warmup():
    blank = Image.new("RGB", (640, 480), (128, 128, 128))
    vision.detect(blank, classes=[0], model="yolo11s-pose.pt")
    vision.detect(blank, classes=[24], model="yolo11m.pt")
    _texts()
    cnclip.embed_images([blank])
    # then one real picture through the whole pipeline, so the first click pays for nothing (model sizes, text vectors, classifier)
    sample = next(iter(sorted((Path(__file__).resolve().parents[1] / "samples").rglob("*.jpg"))), None)
    if sample:
        img = Image.open(sample).convert("RGB")
        analyze(img)
