"""#06 self-test (python orders/06-blade/backend/evaluate.py).

1. 5-fold cross-validation on the cached hand windows (folds = contiguous scene blocks for the Simuletic sets,
   random for COCO): blade recall per image, false-prompt rate per long-object category, at the shipped threshold.
2. Speed: full pipeline (pose + detector + CLIP + model) on 30 test images.
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))
from saig.linmodel import Logistic  # noqa: E402

import engine  # noqa: E402
import train  # noqa: E402


def cv(th: float) -> dict:
    X, rows = train.load_cache()
    keys = [(r["set"], r["img"]) for r in rows]
    rng = np.random.RandomState(0)
    fold = {}
    for s in sorted({k[0] for k in keys}):
        ks = sorted({k for k in keys if k[0] == s})
        for i, k in enumerate(ks):
            fold[k] = (i * 5) // len(ks) if s != "coco_long" else rng.randint(5)
    ok = np.array([r["src"] != "none" for r in rows])
    usable = np.array([r["pos"] or not r["has_knife"] for r in rows])
    y = np.array([r["pos"] for r in rows])
    p = np.zeros(len(rows))
    for f in range(5):
        tr = [i for i in range(len(rows)) if ok[i] and usable[i] and fold[keys[i]] != f]
        m = Logistic().fit(X[tr], y[tr], l2=0.1, it=1500)
        for i in range(len(rows)):
            if ok[i] and fold[keys[i]] == f:
                p[i] = m.prob(X[i])
    img = defaultdict(lambda: {"p": 0.0, "pp": 0.0})
    for i, r in enumerate(rows):
        d = img[keys[i]]
        d["p"], d["kind"], d["knife"] = max(d["p"], p[i]), r["kind"], r["has_knife"]
        if r["pos"]:
            d["pp"] = max(d["pp"], p[i])
    kn = [d for d in img.values() if d["knife"]]
    neg = [d for d in img.values() if not d["knife"] and d["kind"] != "无"]
    per = defaultdict(lambda: [0, 0])
    for d in neg:
        per[d["kind"]][1] += 1
        per[d["kind"]][0] += d["p"] >= th
    curve = []
    for t in (0.4, 0.5, 0.6, 0.7):
        curve.append({"threshold": t, "recall": f"{sum(d['pp'] >= t for d in kn)}/{len(kn)}",
                      "long_fp": f"{sum(d['p'] >= t for d in neg)}/{len(neg)}"})
    rec = sum(d["pp"] >= th for d in kn)
    fp = sum(d["p"] >= th for d in neg)
    return {"threshold": th, "blade_recall": f"{rec}/{len(kn)} = {rec / len(kn):.1%}",
            "long_object_fp": f"{fp}/{len(neg)} = {fp / len(neg):.1%}",
            "per_category_fp": {k: f"{a}/{b}" for k, (a, b) in sorted(per.items(), key=lambda kv: -kv[1][1])},
            "curve": curve,
            "note": "按图片计：刀具图只有当刀所在的手部窗口超过阈值才算召回；长条物图任何窗口超过阈值都算误报"}


def extra(n_umb: int = 40, n_phone: int = 20) -> dict:
    """Out-of-training negatives: Pedestrian-1K people holding umbrellas / phones (Simuletic, CC BY-NC)."""
    import random

    from PIL import Image
    ped = train.ROOT / "datasets/eval/ped1k"
    rows = [json.loads(ln) for ln in (ped / "metadata.jsonl").read_text("utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if (ped / r["image"]).exists()]
    rnd = random.Random(3)
    pick = rnd.sample([r for r in rows if r["attributes"]["accessory"] == "a colorful umbrella"], n_umb) + \
        rnd.sample([r for r in rows if r["attributes"]["accessory"] == "holding a smartphone"], n_phone)
    fp, ms = 0, []
    for r in pick:
        im = Image.open(ped / r["image"])
        im.thumbnail((1024, 1024))
        t = time.perf_counter()
        fp += engine.analyze(im)["blade"]
        ms.append((time.perf_counter() - t) * 1000)
    return {"name": f"Pedestrian-1K 手持雨伞 {n_umb} 张 + 手机 {n_phone} 张（合成 CCTV，未参与训练）",
            "fp": f"{fp}/{len(pick)} = {fp / len(pick):.1%}", "ms_mean": round(float(np.mean(ms))), "ms_max": round(float(np.max(ms)))}


def speed(n: int = 30) -> dict:
    from PIL import Image
    fs = sorted((train.E / "cctv-knife-d" / "images").glob("*"))[-n // 2:] + \
        sorted((train.E / "CCTV_Weapon_" / "images").glob("*"))[-n // 2:]
    engine.warmup()
    ms = []
    for f in fs:
        t = time.perf_counter()
        engine.analyze(Image.open(f))
        ms.append((time.perf_counter() - t) * 1000)
    return {"images": len(ms), "ms_mean": round(float(np.mean(ms))), "ms_max": round(float(np.max(ms)))}


if __name__ == "__main__":
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "hardware": "x86_64 CPU 4 线程，无 GPU",
           "pipeline": "YOLO11s-pose 找手腕 → 手部窗口 + YOLO11m 低阈值刀具框 → CLIP ViT-B/32 → 逻辑回归",
           "data": "Simuletic CCTV 刀具（CC BY 4.0）、Simuletic 步枪/雨伞中的雨伞图（CC BY-NC 4.0，仅本地评测）、"
                   "COCO val2017 手持雨伞/球棒/球拍/手机/瓶子/热狗/牙刷/滑雪板的人",
           }
    prev = HERE / "eval_results.json"
    if "--no-cv" in sys.argv and prev.exists():
        out["cv"] = json.loads(prev.read_text("utf-8"))["cv"]
    else:
        out["cv"] = cv(engine.DEFAULT_CFG["threshold"])
    print(json.dumps(out["cv"], ensure_ascii=False, indent=1))
    if "--no-speed" not in sys.argv:
        engine.warmup()
        out["extra"] = extra()
        print(out["extra"])
        out["speed"] = speed()
        print(out["speed"])
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
