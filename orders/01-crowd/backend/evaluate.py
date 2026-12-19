"""Blind self-test of the counting pipeline. Writes eval_results.json (shown in the app).

Sets (fixed random seed 2026, 30 images each). Routing thresholds were tuned on the
"调参集" (shuffled positions 0-29); the headline numbers are the "留出盲测" set (positions 30-59),
which was never looked at while tuning. INT8 calibration used positions 100-111.
  * ShanghaiTech Part A test (dense)   * ShanghaiTech Part B test (street, medium)
  * COCO128 images containing people (sparse, everyday photos)
ShanghaiTech is fetched by tools/get_eval_data.py (research dataset, not redistributed here).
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

EVAL = ROOT / "datasets" / "eval"


def sets():
    out = {}
    try:
        import pyarrow.parquet as pq

        for part in "AB":
            f = EVAL / f"shanghaitech_{part}_test.parquet"
            if f.exists():
                rows = pq.read_table(f, columns=["file_name", "image", "count"]).to_pylist()
                random.Random(2026).shuffle(rows)
                load = lambda rs: [(r["file_name"], Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB"),  # noqa: E731
                                    r["count"]) for r in rs]
                out[f"ShanghaiTech {part} 留出盲测"] = load(rows[30:60])
                out[f"ShanghaiTech {part} 调参集"] = load(rows[:30])
    except ImportError:
        pass
    coco = ROOT / "datasets" / "coco128"
    # COCO marks dense spectator areas as "iscrowd" and leaves them out of the per-person labels, so the
    # label count is far below the real head count. Such images cannot be scored and are listed here.
    EXCLUDE = {"000000000544.jpg": "棒球场看台有数百名观众，COCO 只标了场上 13 人（看台为 iscrowd 区域）"}
    rows = []
    for lab in sorted((coco / "labels" / "train2017").glob("*.txt")):
        img = coco / "images" / "train2017" / (lab.stem + ".jpg")
        n = sum(1 for ln in lab.read_text().splitlines() if ln.split()[0] == "0")
        if img.exists() and n and img.name not in EXCLUDE:
            rows.append((img.name, Image.open(img).convert("RGB"), n))
    random.Random(2026).shuffle(rows)
    out["COCO128"] = rows[:30]
    out["_excluded"] = EXCLUDE
    return out


def main():
    engine.warmup()
    result = {"generated": time.strftime("%Y-%m-%d %H:%M"), "seed": 2026,
              "hardware": f"{platform.machine()} CPU {__import__('os').cpu_count()} 线程，无 GPU",
              "pipeline": "自动：YOLO11s 检测 + DM-Count(QNRF@768) 粗估路由 → 稀疏用检测 / 中等用 SHB / 高密度 SHA+QNRF 融合",
              "sets": {}}
    plan = []
    all_sets = sets()
    result["excluded"] = all_sets.pop("_excluded")
    for name, rows in all_sets.items():
        plan.append((name, "auto", rows))
        if "留出" in name:  # the per-camera scene profile an operator would set once
            plan.append((name.replace("留出盲测", "留出盲测·固定场景"), "dense" if " A " in name else "medium", rows))
        if name == "COCO128":
            plan.append(("COCO128·固定场景", "sparse", rows))
    for name, mode, rows in plan:
        per, ms = [], []
        for fname, im, n in rows:
            r = engine.analyze(im, {"mode": mode})
            err = abs(r["in_zone_exact"] - n) / n
            per.append({"image": fname, "truth": n, "pred": round(r["in_zone_exact"], 1), "mode": r["mode"],
                        "err_pct": round(err * 100, 1), "ms": r["ms"]})
            ms.append(r["ms"])
        errs = [p["err_pct"] for p in per]
        result["sets"][name] = {
            "mode": mode, "images": len(per), "MAPE_pct": round(statistics.mean(errs), 2),
            "median_err_pct": round(statistics.median(errs), 1),
            "within_10pct": f"{sum(e <= 10 for e in errs)}/{len(errs)}",
            "MAE": round(statistics.mean(abs(p["pred"] - p["truth"]) for p in per), 1),
            "ms_mean": round(statistics.mean(ms)), "ms_max": round(max(ms)), "rows": per}
        print(name, {k: v for k, v in result["sets"][name].items() if k != "rows"}, flush=True)
    (HERE / "eval_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
