"""Train the #06 hand-window blade model and cache every evaluation window.

Data (python tools/get_eval_data.py knife, plus the COCO shard from `coco`):
  sim_knife    Simuletic CCTV knife sample (CC BY 4.0): people carrying knives, synthetic
  sim_umbrella Simuletic CCTV rifle-vs-umbrella sample (CC BY-NC 4.0): folded umbrellas in hand (local eval only)
  coco_long    COCO val2017 people with umbrellas, bats, rackets, phones, bottles, hot dogs, toothbrushes, skis
Split: first 60 % of each Simuletic set by file name (scenes are contiguous) and even COCO ids = train; rest = test.
"""
import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from saig import clip  # noqa: E402
from saig.linmodel import Logistic  # noqa: E402

import engine  # noqa: E402

E = ROOT / "datasets" / "eval" / "knife"
CACHE = E / "cache.npz"
LONG = {25: "雨伞", 34: "球棒", 38: "球拍", 67: "手机", 39: "瓶子", 52: "热狗", 79: "牙刷", 30: "滑雪板"}


def yolo_boxes(lab: Path, W, H, cls):
    out = []
    for ln in lab.read_text().splitlines():
        v = ln.split()
        if v and v[0] == cls:
            cx, cy, w, h = map(float, v[1:5])
            out.append([(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H])
    return out


def images():
    for tag, d, kcls in (("sim_knife", "cctv-knife-d", "1"), ("sim_umbrella", "CCTV_Weapon_", None)):
        fs = sorted((E / d / "images").glob("*"))
        cut = int(len(fs) * 0.6)
        for i, p in enumerate(fs):
            img = Image.open(p).convert("RGB")
            lab = E / d / "labels" / (p.stem + ".txt")
            knives = yolo_boxes(lab, *img.size, kcls) if kcls else []
            if tag == "sim_umbrella" and not yolo_boxes(lab, *img.size, "2"):
                continue  # rifle-only frames are not part of this order
            yield tag, p.name, ("train" if i < cut else "test"), img, knives, ("刀具" if knives else ("雨伞" if tag == "sim_umbrella" else "无"))
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
    n = 0
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
            cats = r["objects"]["category"]
            hit = [c for c in cats if c in LONG]
            if 0 in cats and hit and 43 not in cats and 76 not in cats:
                img = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
                yield "coco_long", str(r["image_id"]), ("train" if r["image_id"] % 2 == 0 else "test"), img, [], LONG[hit[0]]
                n += 1
                if n >= 200:
                    return


def build_cache():
    X, rows = [], []
    for k, (tag, name, split, img, knives, kind) in enumerate(images()):
        _people, wins = engine.candidates(img)
        if wins:
            embs = clip.embed([img.crop([int(v) for v in w["box"]]) for w in wins])
            for w, e in zip(wins, embs):
                b = w["box"]
                pos = any(b[0] <= (q[0] + q[2]) / 2 <= b[2] and b[1] <= (q[1] + q[3]) / 2 <= b[3] for q in knives)
                X.append(engine.features(e, w["det"]))
                rows.append({"set": tag, "img": name, "split": split, "kind": kind, "pos": bool(pos), "src": w["src"],
                             "has_knife": bool(knives)})
        else:
            rows.append({"set": tag, "img": name, "split": split, "kind": kind, "pos": False, "src": "none",
                         "has_knife": bool(knives)})
            X.append([np.nan] * (len(engine.ZS) + 1 + 512))
        if k % 50 == 0:
            print(k, tag, name, len(wins), flush=True)
    np.savez_compressed(CACHE, X=np.array(X, np.float32), rows=json.dumps(rows, ensure_ascii=False))


def load_cache():
    d = np.load(CACHE)
    return d["X"], json.loads(str(d["rows"]))


if __name__ == "__main__":
    if not CACHE.exists() or "--rebuild" in sys.argv:
        build_cache()
    X, rows = load_cache()
    # final model: every usable window (the 5-fold numbers in evaluate.py are the honest estimate)
    tr = [i for i, r in enumerate(rows) if r["src"] != "none" and (r["pos"] or not r["has_knife"])]
    m = Logistic().fit(X[tr], [rows[i]["pos"] for i in tr], l2=0.1, it=1500)
    d = m.to_json()
    d["trained_on"] = f"Simuletic 刀具/雨伞 + COCO 长条物，全部 {len(tr)} 个手部窗口（l2=0.1）"
    (HERE / "blade_model.json").write_text(json.dumps(d), "utf-8")
    print("saved", len(tr), sum(rows[i]["pos"] for i in tr))
