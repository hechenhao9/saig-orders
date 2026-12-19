"""Train the #08 linear probes on samples/manifest.json and write cover_model.json.

Features (detection + Chinese-CLIP embeddings of the largest person) are cached in data/cover08_feats.pkl, keyed by
file name, so the self-test's leave-one-out run does not recompute them.
python orders/08-cover/backend/train_probe.py
"""
import json
import pickle
import sys
import time
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
import engine  # noqa: E402
import probe  # noqa: E402

CACHE = ROOT / "data" / "cover08_feats.pkl"


def sample_features(man: list[dict]) -> list[dict]:
    """engine.features() of every sample picture, with its truth label; cached on disk."""
    cache = pickle.loads(CACHE.read_bytes()) if CACHE.exists() else {}
    for x in man:
        if x["file"] not in cache:
            cache[x["file"]] = engine.features(Image.open(HERE / "samples" / x["file"]))
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_bytes(pickle.dumps(cache))
    return [{**cache[x["file"]], "truth": x["truth"], "file": x["file"]} for x in man]


def rows(feats: list[dict]) -> list[dict]:
    return [{"truth": f["truth"], **engine.largest(f)} for f in feats]


def main():
    man = json.loads((HERE / "samples/manifest.json").read_text("utf-8"))["images"]
    feats = sample_features(man)
    model = probe.train(rows(feats))
    probe.save(model, engine.MODEL, {
        "generated": time.strftime("%Y-%m-%d %H:%M"), "images": len(feats),
        "features": "Chinese-CLIP ViT-B/16 图像向量：全脸遮挡=[头部, 全身]，超大件包裹=[全身, 整图]",
        "method": f"岭回归线性探针（lambda={probe.LAMBDA}，判定边界 {probe.MARGIN}）"})
    print("saved", engine.MODEL, {k: len(w) for k, w in model.items()})


if __name__ == "__main__":
    main()
