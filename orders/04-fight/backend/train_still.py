"""Train and cross-validate the #04 still-image conflict model (the order processes images only).

Positives : Simuletic CCTV Aggressive Poses (CC BY 4.0, synthetic CCTV, 103 stills).
Negatives : the hard cases the order names — HMDB51 hug / kiss / shake hands / clap / sword exercise / fencing / cartwheel /
            somersault (CC BY 4.0, one middle still per clip), COCO val2017 photos with two or more people
            (sports, crowds), Pedestrian-1K pedestrians.
Second domain: SD-Turbo 打架 / 拥抱 / 跳舞 / 打闹 / 表演 / 正常 images (marked AI生成). They are first held out to measure the
            cross-domain gap (model fitted without them), then included in the cross-validated, shipped model.
No real surveillance footage is used (RWF-2000 is collected from real CCTV and is therefore not used).

Features per still: CLIP ViT-B/32 of the whole frame and of the closest group of people (+ zero-shot scores for
fighting / hugging / dancing / playing / normal) + group geometry. 5-fold grouped cross-validation, then a final fit.
python orders/04-fight/backend/train_still.py [--rebuild]
"""
import io
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from saig.linmodel import Logistic  # noqa: E402

import engine  # noqa: E402

E = ROOT / "datasets" / "eval" / "fight"
CACHE = E / "still_cache.npz"
L2, THR = 0.2, 0.5


def mid_frame(p: Path) -> Image.Image | None:
    cap = cv2.VideoCapture(str(p))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    cap.set(cv2.CAP_PROP_POS_FRAMES, n // 2)
    ok, fr = cap.read()
    cap.release()
    return Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)) if ok else None


def items():
    for p in sorted((E / "simuletic").glob("*.jpg")):
        yield (lambda p=p: Image.open(p)), 1, "Simuletic 打斗姿态", "sim_" + p.stem
    gen = HERE / "samples" / "gen.json"
    if gen.exists():
        for x in json.loads(gen.read_text("utf-8")):
            f = HERE / "samples" / x["file"]
            yield (lambda f=f: Image.open(f)), int(x["truth"] == "打架"), "AI生成·" + x["truth"], "gen_" + x["file"]
    for p in sorted((E / "hmdb").glob("*.avi")):
        cls = p.name.split("__")[0]
        yield (lambda p=p: mid_frame(p)), 0, "HMDB·" + cls, "hmdb_" + p.name.rsplit("_", 1)[0]
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
    n = 0
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
            if sum(c == 0 for c in r["objects"]["category"]) >= 2 and n < 250:
                n += 1
                b = r["image"]["bytes"]
                yield (lambda b=b: Image.open(io.BytesIO(b))), 0, "COCO 多人照片", f"coco_{r['image_id']}"
    d = ROOT / "datasets/eval/ped1k"
    ps = sorted(d.glob("ped_*_img1.png"))
    random.Random(4).shuffle(ps)
    for p in ps[:80]:
        yield (lambda p=p: Image.open(p)), 0, "Pedestrian-1K 行人", "ped_" + p.stem


def feats(img: Image.Image) -> list[float]:
    ew, ec, g, _ = engine.frame_parts(img.convert("RGB"))
    return engine.still_features(ew) + engine.still_features(ec) + list(g)


def build(rebuild: bool = False):
    """Incremental: stills already in the cache are reused (new AI images can be added without recomputing)."""
    old = {}
    if CACHE.exists() and not rebuild:
        X0, r0 = load()
        old = {(r["group"], r["cat"], r.get("i", 0)): (x, r) for x, r in zip(X0, r0)}
    X, rows = [], []
    t0 = time.perf_counter()
    seen = defaultdict(int)
    for k, (load_img, y, cat, grp) in enumerate(items()):
        i = seen[(grp, cat)]
        seen[(grp, cat)] += 1
        if (grp, cat, i) in old:
            x, r = old[(grp, cat, i)]
            X.append(x)
            rows.append({**r, "y": y})
            continue
        img = load_img()
        if img is None:
            continue
        img = img.convert("RGB")
        img.thumbnail((960, 960))
        X.append(feats(img))
        rows.append({"y": y, "cat": cat, "group": grp, "i": i})
        if k % 50 == 0:
            print(k, cat, f"{time.perf_counter() - t0:.0f}s", flush=True)
    np.savez(CACHE, X=np.array(X, np.float32), rows=json.dumps(rows, ensure_ascii=False))


def load():
    d = np.load(CACHE)
    return d["X"], json.loads(str(d["rows"]))


def cv(X, rows, k=5):
    y = np.array([r["y"] for r in rows])
    groups = sorted({r["group"] for r in rows})
    random.Random(19).shuffle(groups)
    fold = {g: i % k for i, g in enumerate(groups)}
    P = np.zeros(len(rows))
    for f in range(k):
        te = np.array([fold[r["group"]] == f for r in rows])
        w = Logistic().fit(X[~te], y[~te], l2=L2, it=1500)
        P[te] = [w.prob(x) for x in X[te]]
    return P


def report(P, rows, thr=THR):
    y = np.array([r["y"] for r in rows])
    per = defaultdict(lambda: [0, 0])
    for p, r in zip(P, rows):
        per[r["cat"]][0] += int(p >= thr)
        per[r["cat"]][1] += 1
    hard = [r["cat"] for r in rows if r["y"] == 0 and (r["cat"].startswith("HMDB") or r["cat"].startswith("AI生成"))]
    hp = [p for p, r in zip(P, rows) if r["y"] == 0 and r["cat"] in hard]
    allneg = P[y == 0]
    return {"threshold": thr,
            "recall": f"{int((P[y == 1] >= thr).sum())}/{int((y == 1).sum())} = {(P[y == 1] >= thr).mean():.1%}",
            "hard_negative_fp": f"{int((np.array(hp) >= thr).sum())}/{len(hp)} = {(np.array(hp) >= thr).mean():.1%}",
            "all_negative_fp": f"{int((allneg >= thr).sum())}/{len(allneg)} = {(allneg >= thr).mean():.1%}",
            "per_category": {c: f"{a}/{b}" for c, (a, b) in sorted(per.items())}}


def main():
    if "--no-build" not in sys.argv:
        build("--rebuild" in sys.argv)
    X, rows = load()
    y = np.array([r["y"] for r in rows])
    # 1) cross-domain check: fit without any SD-Turbo picture, score the SD-Turbo pictures (other generator, other style)
    held = np.array([r["cat"].startswith("AI生成") for r in rows])
    cross = None
    if held.any():
        m0 = Logistic().fit(X[~held], y[~held], l2=L2, it=1500)
        cross = report(np.array([m0.prob(x) for x in X[held]]), [r for r, h in zip(rows, held) if h])
    # 2) the shipped model: both positive domains, 5-fold grouped cross-validation, then a fit on everything
    P = cv(X, rows)
    res = report(P, rows)
    res["curve"] = [{k: v for k, v in report(P, rows, t).items() if k in ("threshold", "recall", "hard_negative_fp", "all_negative_fp")}
                    for t in (0.3, 0.4, 0.5, 0.6, 0.7)]
    m = Logistic().fit(X, y, l2=L2, it=1500)
    d = json.loads(engine.MODEL_FILE.read_text("utf-8")) if engine.MODEL_FILE.exists() else {}
    d = {"still2": m.to_json(), "trained_on": f"{len(rows)} 张：正例 {int(y.sum())}，负例 {int((y == 0).sum())}（l2={L2}）",
         "features": "CLIP 整图 + 人群互动区域 + 零样本 + 人群几何"}
    engine.MODEL_FILE.write_text(json.dumps(d), "utf-8")
    out = HERE / "eval_results.json"
    ev = json.loads(out.read_text("utf-8")) if out.exists() else {}
    if cross:
        ev["cross_domain"] = {"name": "跨域检验：训练时不放任何 SD-Turbo 生成图，再给这些图打分", **cross}
        print(json.dumps(ev["cross_domain"], ensure_ascii=False, indent=1))
    ev.pop("held_out", None)
    ev.update({"generated": time.strftime("%Y-%m-%d %H:%M"), "cv": res, "trained_on": d["trained_on"],
               "data": "Simuletic CCTV 打斗姿态（CC BY 4.0）、SD-Turbo 生成图（标“AI生成”）、HMDB51 拥抱/亲吻/握手/鼓掌/剑术/击剑/侧手翻/空翻（CC BY 4.0）、COCO val2017 多人照片、Pedestrian-1K 行人；未使用 RWF-2000 等真实监控视频"})
    out.write_text(json.dumps(ev, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
