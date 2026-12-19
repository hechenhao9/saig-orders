"""Build #04 samples/: example stills + demo sequences (samples/manifest.json).

- 打架: Simuletic CCTV Aggressive Poses (CC BY 4.0, synthetic CCTV) + SD-Turbo images (marked AI生成)
- 容易混的: HMDB51 middle stills (hug, kiss, shake hands, fencing, sword exercise, cartwheel; CC BY 4.0) and
  SD-Turbo 拥抱 / 跳舞 / 打闹 / 表演 / 正常 images (marked AI生成)
- 3 demo sequences "of one camera": ordinary stills, then a conflict, then ordinary stills again; and a sequence with
  hugging / dancing only (no prompt expected). They are stitched from different pictures and labelled 示意.
python orders/04-fight/backend/make_samples.py
"""
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE / "backend"))
from PIL import Image  # noqa: E402

from train_still import E, mid_frame  # noqa: E402

S = HERE / "samples"


def save(im, rel):
    p = S / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    im = im.convert("RGB")
    im.thumbnail((800, 800))
    im.save(p, quality=86)
    return rel


def main():
    rnd = random.Random(4)
    imgs = []
    sim = sorted((E / "simuletic").glob("*.jpg"), key=lambda p: int(p.stem.rsplit("_", 1)[1]))
    for p in sim[:16]:
        imgs.append({"file": save(Image.open(p), f"sim/{p.name}"), "truth": "打架", "source": "Simuletic CCTV 打斗姿态（合成，CC BY 4.0）"})
    gen = json.loads((S / "gen.json").read_text("utf-8")) if (S / "gen.json").exists() else []
    for x in gen:
        imgs.append({"file": x["file"], "truth": x["truth"], "source": x["source"]})
    want = {"hug": "拥抱", "kiss": "亲吻", "shake_hands": "握手", "fencing": "击剑表演", "sword_exercise": "剑术表演", "cartwheel": "侧手翻"}
    hm = sorted((E / "hmdb").glob("*.avi"))
    for cls, name in want.items():
        ps = [p for p in hm if p.name.startswith(cls + "__")]
        rnd.shuffle(ps)
        for p in ps[:3]:
            im = mid_frame(p)
            if im is not None:
                imgs.append({"file": save(im, f"hmdb/{p.stem}.jpg"), "truth": name, "source": "HMDB51（CC BY 4.0）"})
    ped = sorted((ROOT / "datasets/eval/ped1k").glob("ped_*_img2.png"))
    rnd.shuffle(ped)
    normal = [save(Image.open(p), f"ped/{p.stem}.jpg") for p in ped[:14]]
    fights = [x["file"] for x in imgs if x["truth"] == "打架"]
    soft = [x["file"] for x in imgs if x["truth"] in ("拥抱", "亲吻", "握手", "跳舞", "打闹", "表演")]
    seqs = [
        {"name": "① 地铁通道：正常→冲突→散开", "files": normal[:6] + fights[1:5] + normal[6:12]},
        {"name": "② 停车场：短暂推搡后结束", "files": normal[2:8] + fights[5:8] + normal[8:14]},
        {"name": "③ 广场：拥抱、跳舞、打闹（不应提示）", "files": normal[:3] + soft[:10] + normal[3:6]},
    ]
    (S / "manifest.json").write_text(json.dumps({"images": imgs, "sequences": seqs,
                                                 "note": "连续抓拍为不同图片拼接的示意序列；Pedestrian-1K（Simuletic，CC BY-NC 4.0）作正常画面"},
                                                ensure_ascii=False, indent=1), "utf-8")
    from collections import Counter
    print(len(imgs), Counter(x["truth"] for x in imgs))


if __name__ == "__main__":
    main()
