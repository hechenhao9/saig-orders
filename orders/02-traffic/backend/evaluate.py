"""Self-test for #02 on public COCO val2017 street images. Writes eval_results.json.

Part 1 · 三类识别准确率: 60 COCO val2017 images that contain vehicles (seed 2026, none of them used
for the demo crops). A prediction is correct when IoU >= 0.5 with a ground-truth object of the same
3-way class. Reported per class and per COCO size bucket (small < 32x32 px, medium, large), plus the
headline number on medium+large objects (what a fixed street camera actually needs to see).
Part 2 · 禁行区事件: a 1-hour synthetic replay (one still every 10 s = 360 stills) built from COCO crops
with known ground truth; reports event recall and false alarms per hour.
"""
import io
import json
import platform
import random
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from PIL import Image  # noqa: E402

import engine  # noqa: E402
import replay  # noqa: E402

COCO_TO3 = {0: "行人", 2: "机动车", 5: "机动车", 7: "机动车", 1: "非机动车", 3: "非机动车"}


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def size_bucket(b):
    a = (b[2] - b[0]) * (b[3] - b[1])
    return "small" if a < 32 * 32 else ("medium" if a < 96 * 96 else "large")


def part1(n=60):
    import pyarrow.parquet as pq

    src = ROOT / "datasets" / "eval" / "coco_val_0.parquet"
    used = {c["coco_image_id"] for c in json.loads((ROOT / "datasets/coco_crops/index.json").read_text("utf-8"))["crops"]}
    rows = []
    pf = pq.ParquetFile(src)
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
            cats = r["objects"]["category"]
            if r["image_id"] in used or not any(c in (1, 2, 3, 5, 7) for c in cats):
                continue
            rows.append(r)
    random.Random(2026).shuffle(rows)
    rows = rows[:n]
    stats = {k: {"tp": 0, "fp": 0, "fn": 0} for k in ("行人", "机动车", "非机动车")}
    by_size = {s: {"tp": 0, "fn": 0} for s in ("small", "medium", "large")}
    ml = {"tp": 0, "fp": 0, "fn": 0, "confused": 0}
    ms = []
    engine_cfg = dict(engine.DEFAULT_CFG)
    for r in rows:
        img = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
        res = engine.analyze(img, engine_cfg)
        ms.append(res["ms"])
        preds = [(("行人" if o["cls3"] == "骑行者" else o["cls3"]), o["box"]) for o in res["objects"]]
        gts = [(COCO_TO3[c], b) for c, b in zip(r["objects"]["category"], r["objects"]["bbox"]) if c in COCO_TO3]
        used_p = set()
        for gc, gb in gts:
            best, bj, bcls = 0, -1, None
            for j, (pc, pb) in enumerate(preds):
                if j in used_p:
                    continue
                v = iou(gb, pb)
                if v > best:
                    best, bj, bcls = v, j, pc
            big = size_bucket(gb) != "small"
            if best >= 0.5 and bcls == gc:
                used_p.add(bj)
                stats[gc]["tp"] += 1
                by_size[size_bucket(gb)]["tp"] += 1
                if big:
                    ml["tp"] += 1
            else:
                stats[gc]["fn"] += 1
                by_size[size_bucket(gb)]["fn"] += 1
                if big:
                    ml["fn"] += 1
                    if best >= 0.5 and bcls != gc:
                        ml["confused"] += 1
        for j, (pc, pb) in enumerate(preds):
            if j not in used_p:
                stats[pc]["fp"] += 1
                if size_bucket(pb) != "small":
                    ml["fp"] += 1
    per = {}
    for k, v in stats.items():
        p = v["tp"] / max(1, v["tp"] + v["fp"])
        rc = v["tp"] / max(1, v["tp"] + v["fn"])
        per[k] = {**v, "precision": round(p * 100, 1), "recall": round(rc * 100, 1),
                  "F1": round(200 * p * rc / max(1e-9, p + rc), 1)}
    p = ml["tp"] / max(1, ml["tp"] + ml["fp"])
    rc = ml["tp"] / max(1, ml["tp"] + ml["fn"])
    return {"images": len(rows), "per_class_all_sizes": per,
            "recall_by_size": {k: round(v["tp"] / max(1, v["tp"] + v["fn"]) * 100, 1) for k, v in by_size.items()},
            "medium_large": {**ml, "precision": round(p * 100, 1), "recall": round(rc * 100, 1),
                             "F1": round(200 * p * rc / max(1e-9, p + rc), 1)},
            "ms_mean": round(statistics.mean(ms)), "ms_max": round(max(ms))}


def main():
    vision_warm = Image.new("RGB", (640, 480))
    engine.analyze(vision_warm)
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "hardware": f"{platform.machine()} CPU，无 GPU",
           "model": f"{engine.DEFAULT_CFG['model']} @960, conf {engine.DEFAULT_CFG['conf']}"}
    if (ROOT / "datasets/eval/coco_val_0.parquet").exists():
        out["accuracy"] = part1()
        print("accuracy", json.dumps({k: v for k, v in out["accuracy"].items()}, ensure_ascii=False))
    out["replay"] = replay.run_replay(minutes=60, step_s=10, seed=7)
    print("replay", json.dumps({k: v for k, v in out["replay"].items() if k != "events"}, ensure_ascii=False))
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
