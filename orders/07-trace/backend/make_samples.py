"""Build the 4-camera demo gallery from Pedestrian-1K (Simuletic, CC BY-NC 4.0, synthetic CCTV; see README).

Each chosen person's views 1–4 are spread over cameras A1–A4 along a random walking route with 1–4 minutes
between cameras, so the same person appears once per camera in time order. Times are seconds after midnight
(the app re-dates them to today). python orders/07-trace/backend/make_samples.py  (needs tools/get_eval_data.py ped1k)
"""
import json
import random
import re
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
SRC = ROOT / "datasets/eval/ped1k"
OUT = HERE / "samples" / "gallery"
CAMS = ["A1 地铁B口闸机", "A2 换乘通道", "A3 商场中庭", "A4 步行街北口"]
ROUTES = [[0, 1, 2, 3], [3, 2, 1, 0], [0, 1, 3, 2], [1, 2, 3, 0]]


def main(n_people: int = 60):
    rnd = random.Random(7)
    OUT.mkdir(parents=True, exist_ok=True)
    for p in OUT.glob("*.jpg"):
        p.unlink()
    by = {}
    for ln in (SRC / "metadata.jsonl").read_text("utf-8").splitlines():
        if ln.strip():
            r = json.loads(ln)
            if not (SRC / r["image"]).exists():
                continue
            m = re.match(r"ped_(\d+)_img(\d)\.png", r["image"])
            by.setdefault(int(m.group(1)), {})[int(m.group(2))] = r
    people = sorted(p for p, v in by.items() if all(k in v for k in (1, 2, 3, 4)))
    pick = rnd.sample(people, n_people)
    man = []
    for pid in pick:
        route = rnd.choice(ROUTES)
        t = rnd.randint(8 * 3600, 18 * 3600)
        for step, cam in enumerate(route):
            r = by[pid][step + 1]
            im = Image.open(SRC / r["image"]).convert("RGB")
            im.thumbnail((720, 720))
            fn = f"p{pid:03d}_v{step + 1}.jpg"
            im.save(OUT / fn, quality=86)
            man.append({"file": fn, "camera": CAMS[cam], "t": t, "person": pid, "source": "Pedestrian-1K（Simuletic，CC BY-NC 4.0，合成图）"})
            t += rnd.randint(60, 240)
    man.sort(key=lambda m: m["t"])
    (HERE / "samples" / "gallery.json").write_text(json.dumps(man, ensure_ascii=False, indent=0), "utf-8")
    print(len(man), "images,", n_people, "people")


if __name__ == "__main__":
    main()
