"""Build #02 demo samples.

1) 8 street photos from COCO val2017 (outside the 60-image evaluation set and not used for crops),
   with the labelled count of each of the 3 classes so the result can be checked on the spot.
2) a synthetic "forbidden zone" scene (COCO crops pasted on a drawn street, marked 合成示意).
3) two synthetic sequences: a vehicle driving into the forbidden zone, and a bicycle crossing a
   crowd at ~25 km/h next to one riding at ~8 km/h.
"""
import io
import json
import random
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
import pyarrow.parquet as pq  # noqa: E402
from PIL import Image  # noqa: E402
from saig import synth  # noqa: E402

import replay  # noqa: E402

COCO_TO3 = {0: "行人", 2: "机动车", 5: "机动车", 7: "机动车", 1: "非机动车", 3: "非机动车"}
out = HERE / "samples"
shutil.rmtree(out, ignore_errors=True)
for d in ("coco", "synth", "seq_fast", "seq_zone"):
    (out / d).mkdir(parents=True)

# 1) COCO val street photos (same filtering + shuffle as evaluate.py; take rows after the first 60)
used = {c["coco_image_id"] for c in json.loads((ROOT / "datasets/coco_crops/index.json").read_text("utf-8"))["crops"]}
rows = []
pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
for rg in range(pf.num_row_groups):
    for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
        if r["image_id"] in used or not any(c in (1, 2, 3, 5, 7) for c in r["objects"]["category"]):
            continue
        rows.append(r)
random.Random(2026).shuffle(rows)
coco = []
for r in rows[60:]:
    cats = [COCO_TO3[c] for c in r["objects"]["category"] if c in COCO_TO3]
    gt = {k: cats.count(k) for k in ("行人", "机动车", "非机动车")}
    # street-like: at least two classes present, a handful of objects
    if sum(1 for v in gt.values() if v) >= 2 and 4 <= sum(gt.values()) <= 30:
        name = f"coco/{r['image_id']}.jpg"
        Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB").save(out / name, quality=92)
        coco.append({"file": name, "labelled": gt})
    if len(coco) == 8:
        break

# 2) synthetic forbidden-zone still: people walking, one car and one e-bike inside the zone
agents = [{"kind": "person", "idx": i * 7, "x": 120 + i * 120, "y": 520 + (i % 3) * 60} for i in range(9)]
agents += [{"kind": "car", "idx": 4, "x": 640, "y": 600}, {"kind": "motorcycle", "idx": 3, "x": 700, "y": 400},
           {"kind": "bus", "idx": 2, "x": 1050, "y": 280}, {"kind": "bicycle", "idx": 6, "x": 150, "y": 700}]
synth.compose2(agents, seed=11).save(out / "synth/zone.jpg", quality=92)

# 3a) fast bicycle through a crowd
fast = []
for i, (img, t) in enumerate(replay.fast_bike_sequence()):
    img.save(out / f"seq_fast/{i:02d}.jpg", quality=90)
    fast.append({"file": f"seq_fast/{i:02d}.jpg", "t": t})

# 3b) a car drives off the road into the zone, stays, then leaves (one still every 5 s)
rnd = random.Random(5)
peds = [{"kind": "person", "idx": rnd.randrange(999), "x": rnd.uniform(60, 1220), "y": rnd.uniform(330, 710)}
        for _ in range(8)]
zone = []
path = [(1350, 280), (1150, 285), (950, 300), (820, 420), (720, 520), (690, 560), (690, 560), (690, 560),
        (690, 560), (760, 470), (900, 320), (1100, 285), (1350, 280)]
for i, (x, y) in enumerate(path):
    for p in peds:
        p["x"] = min(1240, max(40, p["x"] + rnd.uniform(-20, 20)))
    ag = list(peds) + [{"kind": "car", "idx": 9, "x": x, "y": y},
                       {"kind": "bus", "idx": 1, "x": (i * 120) % 1400 - 60, "y": 270}]
    synth.compose2(ag, seed=11).save(out / f"seq_zone/{i:02d}.jpg", quality=90)
    zone.append({"file": f"seq_zone/{i:02d}.jpg", "t": i * 5})

manifest = {
    "coco": coco,
    "synth": [{"file": "synth/zone.jpg", "zones": replay.ZONES, "note": "合成示意：禁行区内 1 辆轿车 + 1 辆摩托车"}],
    "sequences": {
        "fast": {"title": "自行车高速穿过人群（25 km/h）与慢骑（8 km/h）", "frames": fast,
                 "cfg": {"m_per_px": replay.M_PER_PX, "zones": []}},
        "zone": {"title": "轿车驶入禁行区、停留 25 秒后驶离（每 5 秒一张）", "frames": zone,
                 "cfg": {"m_per_px": replay.M_PER_PX, "zones": replay.ZONES}},
    },
    "license": "COCO val2017 图片：CC BY 4.0 等（见 COCO 官网 Terms of Use）；合成图由 COCO 抠图粘贴到程序绘制的街景，已标“合成示意”。",
}
(out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
print(len(coco), "coco;", len(fast), "fast;", len(zone), "zone")
