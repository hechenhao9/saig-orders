"""Build #08 samples/manifest.json.

- samples/gen/: SD-Turbo test images (tools/gen08_images.py), every one marked "AI生成": 全脸遮挡、超大件包裹 positives,
  汉服 / cosplay / 帽子口罩 / 墨镜 / 头盔 / 普通背包 / 行李箱 negatives.
- samples/coco/: real-photo negatives from COCO val2017 (CC BY annotations, Flickr images) whose COCO-CN human caption
  says the person wears a hat / sunglasses / helmet / mask / costume.
- samples/ped/: ordinary pedestrians from Pedestrian-1K (Simuletic, CC BY-NC 4.0, synthetic CCTV) with backpacks / bags.
python orders/08-cover/backend/make_samples.py  (needs tools/get_eval_data.py coco cococn ped1k)
"""
import io
import json
import random
import re
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
S = HERE / "samples"
WORDS = {"帽子": "帽子", "墨镜": "墨镜", "头盔": "头盔", "口罩": "帽子口罩", "面具": None, "戏服": "cosplay", "装扮": "cosplay",
         "古装": "汉服", "汉服": "汉服", "cos": "cosplay"}


def coco(n=24):
    import pyarrow.parquet as pq
    cap = {}
    for ln in (ROOT / "datasets/eval/coco-cn/imageid.human-written-caption.txt").read_text("utf-8").splitlines():
        k, c = ln.split("\t", 1)
        iid = int(k.split("_")[-1].split("#")[0])
        for w, lab in WORDS.items():
            if w in c and lab:
                cap.setdefault(iid, (lab, c))
    pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
    out = []
    (S / "coco").mkdir(parents=True, exist_ok=True)
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image"]).to_pylist():
            if r["image_id"] in cap and len(out) < n:
                lab, c = cap[r["image_id"]]
                im = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
                im.thumbnail((800, 800))
                f = f"coco/coco_{r['image_id']}.jpg"
                im.save(S / f, quality=88)
                out.append({"file": f, "truth": lab, "caption": c, "positive": False,
                            "source": "COCO val2017（标注 CC BY 4.0，图片版权归 Flickr 原作者）+ COCO-CN 人工中文描述"})
    return out


def ped(n=12):
    d = ROOT / "datasets/eval/ped1k"
    rows = [json.loads(ln) for ln in (d / "metadata.jsonl").read_text("utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if (d / r["image"]).exists() and re.search(r"backpack|handbag|umbrella", r["description"])]
    random.Random(8).shuffle(rows)
    (S / "ped").mkdir(parents=True, exist_ok=True)
    out = []
    for r in rows[:n]:
        im = Image.open(d / r["image"]).convert("RGB")
        im.thumbnail((800, 800))
        f = "ped/" + r["image"].replace(".png", ".jpg")
        im.save(S / f, quality=88)
        out.append({"file": f, "truth": "普通行人", "positive": False, "source": "Pedestrian-1K 合成 CCTV（Simuletic，CC BY-NC 4.0）"})
    return out


if __name__ == "__main__":
    gen = json.loads((S / "gen.json").read_text("utf-8"))
    imgs = gen + coco() + ped()
    (S / "manifest.json").write_text(json.dumps({"images": imgs}, ensure_ascii=False, indent=1), "utf-8")
    from collections import Counter
    print(len(imgs), Counter(x["truth"] for x in imgs))
