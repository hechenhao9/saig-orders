"""Train the lying-vs-not model on the public DeZan fall dataset (train split) and save fall_model.json.

Data: python tools/get_eval_data.py fall   (DeZan/fall-detection, MIT; Simuletic CCTV sample, CC BY 4.0)
Per labelled person: YOLO11s-pose box (IoU>=0.3 with the label) -> features (engine.feature_vector).
Features for every labelled person of every set are cached in datasets/eval/fall/cache.npz for evaluate.py.
"""
import glob
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from saig import clip, vision  # noqa: E402

import engine  # noqa: E402
import posture  # noqa: E402

E = ROOT / "datasets" / "eval" / "fall"
CACHE = E / "cache.npz"
SETS = {  # name: (image glob, class map)
    "dezan_train": ("dezan/fall_dataset/images/train/*.jpg", {"0": "fall", "1": "walk", "2": "sit"}),
    "dezan_val": ("dezan/fall_dataset/images/val/*.jpg", {"0": "fall", "1": "walk", "2": "sit"}),
    "simuletic": ("simuletic/images/*.png", {"0": "fall", "1": "walk"}),
    "coco_hardneg": ("../../fall_hardneg/*.jpg", None),  # datasets/fall_hardneg (in the repo)
}


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / u if u else 0


def labels_for(path: str, cmap, W, H):
    if cmap is None:  # hard-negative crops: one person per image, label in the index file
        return None
    lab = path.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"
    out = []
    for ln in open(lab, encoding="utf-8"):
        v = ln.split()
        if len(v) >= 5:
            cx, cy, w, h = map(float, v[1:5])
            out.append((cmap.get(v[0], "?"), [(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H]))
    return out


def build_cache():
    rows, X = [], []
    hn = json.loads((ROOT / "datasets/fall_hardneg/index.json").read_text("utf-8"))
    for name, (pat, cmap) in SETS.items():
        for p in sorted(glob.glob(str(E / pat))):
            img = Image.open(p).convert("RGB")
            gts = labels_for(p, cmap, *img.size)
            if gts is None:
                lab = hn.get(os.path.basename(p))
                if not lab:
                    continue
                gts = [(lab, [0, 0, img.width, img.height])]
            dets, _ = vision.detect(img, classes=[0], conf=engine.DEFAULT_CFG["conf"], model="yolo11s-pose.pt")
            for g, gb in gts:
                best = max(dets, key=lambda d: iou(d["box"], gb), default=None)
                ok = best is not None and iou(best["box"], gb) >= (0.3 if cmap else 0.2)
                if ok:
                    e = clip.embed([engine.crop(img, best["box"])])[0]
                    X.append(engine.feature_vector(best, e))
                else:
                    X.append([np.nan] * (len(posture.FEATS) + 4 + 512))
                rows.append({"set": name, "file": os.path.basename(p), "label": g, "detected": bool(ok)})
        print(name, sum(r["set"] == name for r in rows), flush=True)
    np.savez_compressed(CACHE, X=np.array(X, np.float32), rows=json.dumps(rows, ensure_ascii=False))


def load_cache():
    d = np.load(CACHE)
    return d["X"], json.loads(str(d["rows"]))


def fit(X, y):
    return posture.Logistic().fit(X, y, l2=0.5)


if __name__ == "__main__":
    if not CACHE.exists() or "--rebuild" in sys.argv:
        build_cache()
    X, rows = load_cache()
    # DeZan train + our hand-labelled COCO sit/squat/bend crops (evaluate.py reports these by 5-fold CV)
    tr = [i for i, r in enumerate(rows) if r["set"] in ("dezan_train", "coco_hardneg") and r["detected"]]
    m = fit(X[tr], [rows[i]["label"] == "fall" for i in tr])
    d = m.to_json()
    d["trained_on"] = f"DeZan/fall-detection train split + COCO 坐/蹲/弯腰难例，共 {len(tr)} 人"
    (HERE / "fall_model.json").write_text(json.dumps(d), "utf-8")
    print("saved", HERE / "fall_model.json")
