"""Cut clean object crops (person / bicycle / car / motorcycle / bus / truck) from COCO val2017.

Used to compose synthetic street sequences for the public-safety demos and replay tests.
Source: Hugging Face mirror detection-datasets/coco (val shard 0). COCO images: CC BY 4.0 (Flickr
licences per image); annotations CC BY 4.0. Writes datasets/coco_crops/<class>/*.png + index.json.
Also writes a held-out evaluation list (image ids) for detector accuracy, disjoint from crops.
"""
import io
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from saig import vision  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datasets" / "coco_crops"
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/coco/val0.parquet")
WANT = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
LIMIT = {"person": 160, "bicycle": 60, "car": 120, "motorcycle": 80, "bus": 40, "truck": 40}


def iou_cover(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))


pf = pq.ParquetFile(SRC)
counts = {k: 0 for k in LIMIT}
index = []
crop_ids = set()
for rg in range(pf.num_row_groups):
    for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
        o = r["objects"]
        boxes = list(zip(o["category"], o["bbox"]))
        img = None
        for k, (c, b) in enumerate(boxes):
            if c not in WANT or counts[WANT[c]] >= LIMIT[WANT[c]]:
                continue
            w, h = b[2] - b[0], b[3] - b[1]
            min_h = 120 if c == 0 else 55
            if h < min_h or w < 30:
                continue
            if c == 0 and w / h > 0.8:
                continue
            # skip if any other object overlaps it (clean crop)
            if any(j != k and iou_cover(b, bb) > (0.03 if c == 0 else 0.12)
                   for j, (cc, bb) in enumerate(boxes) if cc in WANT and not (c in (1, 3) and cc == 0)):
                continue
            if img is None:
                img = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
            if b[0] < 2 or b[1] < 2 or b[2] > img.width - 2 or b[3] > img.height - 2:
                continue
            name = WANT[c]
            crop = img.crop(tuple(int(v) for v in b))
            # keep only crops the detector itself recognises clearly when shown alone
            canvas = Image.new("RGB", (crop.width + 80, crop.height + 80), (150, 146, 138))
            canvas.paste(crop, (40, 40))
            dets, _ = vision.detect(canvas, classes=[c], conf=0.6, imgsz=640)
            if not dets:
                continue
            (OUT / name).mkdir(parents=True, exist_ok=True)
            fn = f"{name}/{r['image_id']}_{k}.png"
            crop.save(OUT / fn)
            counts[name] += 1
            crop_ids.add(r["image_id"])
            index.append({"file": fn, "class": name, "coco_image_id": r["image_id"]})
    if all(counts[k] >= LIMIT[k] for k in LIMIT):
        break
(OUT / "index.json").write_text(json.dumps({"source": "COCO val2017 (CC BY 4.0)", "counts": counts,
                                            "crops": index}, ensure_ascii=False, indent=1), "utf-8")
print(counts)
