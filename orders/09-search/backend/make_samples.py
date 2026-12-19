"""Build samples/gallery: Pedestrian-1K synthetic CCTV people (Simuletic, CC BY-NC 4.0) + COCO val2017 street photos.

Each picture gets a simulated camera and capture time of day (the app re-dates them to *today* on load, so
"下午3点后" works during a demo).  python orders/09-search/backend/make_samples.py [gen_dir]
"""
import io
import json
import random
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]

OUT = HERE / "samples" / "gallery"
CAMS = ["1号摄像头·江滩一号门", "2号摄像头·步行街北口", "3号摄像头·地铁站B口", "4号摄像头·广场东侧", "5号摄像头·黎黄陂路口",
        "6号摄像头·轮渡码头"]
WANT = {24, 25, 26, 28, 1, 2, 3, 5}  # bags, umbrella, vehicles


def main():
    rnd = random.Random(9)
    OUT.mkdir(parents=True, exist_ok=True)
    for p in OUT.glob("*.jpg"):
        p.unlink()
    man = []
    src = ROOT / "datasets/eval/ped1k"
    rows = [json.loads(ln) for ln in (src / "metadata.jsonl").read_text("utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if (ROOT / "datasets/eval/ped1k" / r["image"]).exists()]
    for r in rnd.sample(rows, 140):
        im = Image.open(src / r["image"]).convert("RGB")
        im.thumbnail((720, 720))
        fn = "ped_" + Path(r["image"]).stem + ".jpg"
        im.save(OUT / fn, quality=86)
        man.append({"file": fn, "source": "Pedestrian-1K（Simuletic，CC BY-NC 4.0，合成 CCTV）", "desc": r["description"]})
    pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
    pool = []
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
            cats = set(r["objects"]["category"])
            if 0 in cats or cats & {2, 3, 5}:
                pool.append((len(cats & WANT), r))
    rnd.shuffle(pool)
    pool.sort(key=lambda t: -t[0])
    picked = pool[:60] + rnd.sample(pool[60:], 40)
    for _, r in picked:
        im = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
        im.thumbnail((800, 800))
        fn = f"coco_{r['image_id']}.jpg"
        im.save(OUT / fn, quality=85)
        man.append({"file": fn, "source": "COCO val2017（CC BY 4.0 标注，图片版权归 Flickr 原作者）"})
    rnd.shuffle(man)
    for i, m in enumerate(man):
        m["camera"] = CAMS[i % len(CAMS)]
        m["ts_today"] = int(7 * 3600 + (i / len(man)) * 14 * 3600 + rnd.randint(0, 600))  # 07:00–21:00
    (HERE / "samples" / "gallery.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), "utf-8")
    print(len(man), "images ->", OUT)


if __name__ == "__main__":
    main()
