"""Build #06 demo samples (samples/images + manifest.json) from the held-out end of each source:
Simuletic CCTV knife (CC BY 4.0), COCO val2017 people holding long objects (umbrella, bat, racket, ...),
Pedestrian-1K people with umbrellas / phones (Simuletic, CC BY-NC 4.0, not used in training)."""
import io
import json
import random
import shutil
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
E = ROOT / "datasets/eval/knife"
OUT = HERE / "samples"
LONG = {25: "雨伞", 34: "球棒", 38: "球拍", 67: "手机", 39: "瓶子", 30: "滑雪板"}


def save(im, name, truth, src, man):
    im = im.convert("RGB")
    im.thumbnail((1024, 1024))
    im.save(OUT / "images" / name, quality=88)
    man.append({"file": "images/" + name, "truth": truth, "source": src})


def main():
    rnd = random.Random(6)
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "images").mkdir(parents=True)
    man = []
    ks = sorted((E / "cctv-knife-d" / "images").glob("*"))
    for p in ks[int(len(ks) * 0.6):][::4][:10]:
        save(Image.open(p), "knife_" + p.stem + ".jpg", "刀具", "Simuletic 合成 CCTV 刀具（CC BY 4.0）", man)
    pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
    got = {}
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
            cats = r["objects"]["category"]
            hit = [c for c in cats if c in LONG]
            if r["image_id"] % 2 and 0 in cats and hit and 43 not in cats and got.get(hit[0], 0) < 2:
                got[hit[0]] = got.get(hit[0], 0) + 1
                save(Image.open(io.BytesIO(r["image"]["bytes"])), f"coco_{r['image_id']}.jpg", LONG[hit[0]],
                     "COCO val2017（图片版权归 Flickr 原作者，CC BY 标注）", man)
    ped = ROOT / "datasets/eval/ped1k"
    rows = [json.loads(ln) for ln in (ped / "metadata.jsonl").read_text("utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if (ped / r["image"]).exists()]
    for acc, truth in (("a colorful umbrella", "雨伞"), ("holding a smartphone", "手机")):
        for r in rnd.sample([r for r in rows if r["attributes"]["accessory"] == acc], 3):
            save(Image.open(ped / r["image"]), "ped_" + Path(r["image"]).stem + ".jpg", truth,
                 "Pedestrian-1K 合成 CCTV（Simuletic，CC BY-NC 4.0）", man)
    (OUT / "manifest.json").write_text(json.dumps({"images": man}, ensure_ascii=False, indent=1), "utf-8")
    print(len(man), "samples")


if __name__ == "__main__":
    main()
