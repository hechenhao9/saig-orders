"""Build demo samples: 8 COCO128 crowd photos + one 6-frame synthetic street sequence."""
import json
import random
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
from saig import synth  # noqa: E402

out = HERE / "samples"
shutil.rmtree(out, ignore_errors=True)
(out / "coco").mkdir(parents=True)
(out / "seq").mkdir()

# 1) public photos with several people (COCO128, labels give the ground-truth count)
labs = sorted((synth.COCO / "labels" / "train2017").glob("*.txt"))
picked = []
for lab in labs:
    img = synth.COCO / "images" / "train2017" / (lab.stem + ".jpg")
    n = sum(1 for ln in lab.read_text().splitlines() if ln.split()[0] == "0")
    if img.exists() and n >= 4:
        picked.append((n, lab.stem))
picked = sorted(picked, reverse=True)[:12][::-1]
coco = []
for n, stem in picked[:8]:
    shutil.copy(synth.COCO / "images" / "train2017" / f"{stem}.jpg", out / "coco" / f"{stem}.jpg")
    coco.append({"file": f"coco/{stem}.jpg", "persons_labelled": n})

# 2) synthetic sequence: a crowd builds up in front of a building, people walk in through a gate line
rnd = random.Random(3)
# targets on a loose grid inside the zone so people do not hide each other
slots = [(x + (y % 2) * 40, y) for y in (330, 400, 475, 555, 640, 715) for x in range(440, 1220, 95)]
rnd.shuffle(slots)
agents = []
for i in range(3):  # people already standing in the zone
    tx, ty = slots.pop()
    agents.append({"idx": i, "sx": tx, "sy": ty, "tx": tx, "ty": ty, "on": 0})
for i in range(3, 27):  # walkers come in through the gate line at x=300
    tx, ty = slots.pop()
    agents.append({"idx": i, "sx": rnd.uniform(150, 260), "sy": ty + rnd.uniform(-20, 20),
                   "tx": tx, "ty": ty, "on": (i - 3) * 2 // 3})
SPEED = 70
frames = []
for f in range(24):
    vis = []
    for a in agents:
        if f < a["on"]:
            continue
        dist = ((a["tx"] - a["sx"]) ** 2 + (a["ty"] - a["sy"]) ** 2) ** 0.5
        k = min(1.0, SPEED * (f - a["on"]) / dist) if dist else 1.0
        vis.append({"kind": "person", "idx": a["idx"], "x": a["sx"] + (a["tx"] - a["sx"]) * k,
                    "y": a["sy"] + (a["ty"] - a["sy"]) * k})
    img = synth.compose(vis, seed=11)
    name = f"seq/frame{f}.jpg"
    img.save(out / name, quality=90)
    inside = sum(1 for v in vis if v["x"] > 330)
    frames.append({"file": name, "t": round(f * 0.5, 1), "pasted_people": len(vis), "pasted_in_zone": inside,
                   "true_entered_so_far": sum(1 for a in agents[3:] if f > a["on"] and a["sx"] < 300)})

# 3) optional dense-crowd demo images from ShanghaiTech (only if tools/get_eval_data.py was run;
#    research dataset, kept local and not committed). Taken from the held-out half of the eval split.
extra = []
try:
    import io as _io

    import pyarrow.parquet as pq
    from PIL import Image as _Image

    (out / "sht").mkdir()
    for part, picks in (("B", (30, 33, 36)), ("A", (31, 34, 37))):
        f = HERE.parents[1] / "datasets" / "eval" / f"shanghaitech_{part}_test.parquet"
        if not f.exists():
            continue
        rows = pq.read_table(f, columns=["file_name", "image", "count"]).to_pylist()
        random.Random(2026).shuffle(rows)
        for k in picks:
            r = rows[k]
            name = f"sht/{part}_{r['file_name'].rsplit('.', 1)[0]}.jpg"
            _Image.open(_io.BytesIO(r["image"]["bytes"])).convert("RGB").save(out / name, quality=92)
            extra.append({"file": name, "count": r["count"], "source": f"ShanghaiTech {part}"})
except ImportError:
    pass

manifest = {
    "coco": coco,
    "extra": extra,
    "sequence": {"frames": frames, "zone": [[330, 280], [1270, 280], [1270, 718], [330, 718]],
                 "line": [[300, 718], [300, 280]], "zone_area_m2": 40, "track_px": 220},
    "license": "COCO128 图片来自 COCO 2017（Flickr，CC 系列许可，标注 CC BY 4.0）；合成序列由这些公开图片裁切拼贴，画面右下角带“合成示意”。",
}
(out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
print(json.dumps(manifest, ensure_ascii=False)[:600])
