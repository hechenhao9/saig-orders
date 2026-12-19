"""Build #05 demo samples.

1) 4 COCO val2017 photos with 8–30 labelled people (outside the crop pool) for single-still checks.
2) 4 synthetic sequences, one still every 10 s (COCO person crops on a drawn street, marked 合成示意):
   gather  围聚：9 人陆续走到同一处围成一圈并停留（应提示一次）
   surge   人数突增：约 9 人的正常人流，20 秒内涌入 18 人（应提示一次）
   pass    路过人群 + 短暂停留 40 秒（不应提示）
   zone    公交站候车区（白名单区）里 8 人候车 4 分钟（不应提示；删掉白名单区再跑就会提示）
   The 'gather' frames are reused with a start time inside the 放学接送 period (白名单时段，应抑制).
"""
import io
import json
import math
import random
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from PIL import Image  # noqa: E402

import replay  # noqa: E402

out = HERE / "samples"
shutil.rmtree(out, ignore_errors=True)
for d in ("coco", "gather", "surge", "pass", "zone"):
    (out / d).mkdir(parents=True)

# 1) COCO val photos with groups of people (protest / banner scenes left out on purpose)
AVOID = {100723, 71711}
PICK = [191845, 114884, 143961, 153011]  # 雨天过街、客运站、草坪聚会、餐车广场（按上面的筛选条件挑出后人工确认）
coco = []
try:
    import pyarrow.parquet as pq

    used = {c["coco_image_id"] for c in json.loads((ROOT / "datasets/coco_crops/index.json").read_text("utf-8"))["crops"]}
    pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
    rows = []
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["image_id", "image", "objects"]).to_pylist():
            cats = r["objects"]["category"]
            n = sum(1 for c in cats if c == 0)
            big = sum(1 for c, b in zip(cats, r["objects"]["bbox"]) if c == 0 and b[3] - b[1] >= 60)
            sport = any(c in (29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 42) for c in cats)
            street = sum(1 for c in cats if c in (24, 25, 26, 9, 11, 13, 2, 5))  # bags, umbrellas, lights, cars
            if r["image_id"] not in used and r["image_id"] not in AVOID and 8 <= n <= 30 and big >= 5 and not sport and street >= 2:
                rows.append((r, n))
    random.Random(505).shuffle(rows)
    rows.sort(key=lambda rn: PICK.index(rn[0]["image_id"]) if rn[0]["image_id"] in PICK else 99)
    for r, n in rows:
        img = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
        if img.width < img.height:
            continue
        name = f"coco/{r['image_id']}.jpg"
        img.save(out / name, quality=92)
        coco.append({"file": name, "persons_labelled": n})
        if len(coco) == 4:
            break
except FileNotFoundError:
    pass

STEP = 10
rnd = random.Random(2026)


def passers(k):
    return [{"idx": rnd.randrange(999), "flip": rnd.random() < .5, **dict(zip("XZ", replay.rand_ground(rnd)))}
            for _ in range(k)]


def save_seq(name, per_still):
    frames = []
    for i, agents in enumerate(per_still):
        replay.render_frame(agents).save(out / f"{name}/{i:02d}.jpg", quality=90)
        frames.append({"file": f"{name}/{i:02d}.jpg", "t": i * STEP})
    return frames


# gather: ring forms at (1.0, 13.5) m, one newcomer every 10 s
ring_n, cx, cz = 9, 1.0, 13.5
mem = [{"idx": rnd.randrange(999), "flip": rnd.random() < .5} for _ in range(ring_n)]
R = ring_n * 1.0 / (2 * math.pi)
gather = []
for i in range(24):
    ag = passers(rnd.randint(7, 9))
    for k in range(min(ring_n, i + 1)):
        a = 2 * math.pi * k / ring_n + 0.3
        ag.append({**mem[k], "X": cx + R * math.cos(a) + rnd.uniform(-.1, .1), "Z": cz + 0.9 * R * math.sin(a) + rnd.uniform(-.1, .1)})
    gather.append(ag)

# surge: 18 people pour in over 20 s from still 10 and mill about on the right half
surge = []
for i in range(24):
    ag = passers(rnd.randint(8, 10))
    k = 0 if i < 10 else min(18, (i - 9) * 9)
    for _ in range(k):
        X, Z = replay.rand_ground(rnd, -0.2, 0.95)
        ag.append({"idx": rnd.randrange(999), "flip": rnd.random() < .5, "X": X, "Z": Z})
    surge.append(ag)

# pass: two groups walking through and one group stopping for 40 s
g1 = [{"idx": rnd.randrange(999), "flip": False, "o": (rnd.uniform(-1, 1), rnd.uniform(-.8, .8))} for _ in range(8)]
g2 = [{"idx": rnd.randrange(999), "flip": True, "o": (rnd.uniform(-1, 1), rnd.uniform(-.8, .8))} for _ in range(7)]
stop = [{"idx": rnd.randrange(999), "flip": False} for _ in range(7)]
pss = []
for i in range(20):
    ag = passers(rnd.randint(7, 9))
    t = i * STEP
    for g, z, v, t0 in ((g1, 12.0, 0.9, 0), (g2, 15.0, -0.9, 60)):
        if t >= t0:
            x0 = (-replay.x_lim(z) if v > 0 else replay.x_lim(z)) + v * (t - t0)
            if abs(x0) < replay.x_lim(z) + 1:
                ag += [{"idx": m["idx"], "flip": m["flip"], "X": x0 + m["o"][0], "Z": z + m["o"][1]} for m in g]
    if 110 <= t < 150:
        ag += [{**m, "X": -1.5 + 1.1 * math.cos(2 * math.pi * k / 7), "Z": 13 + 0.9 * math.sin(2 * math.pi * k / 7)}
               for k, m in enumerate(stop)]
    pss.append(ag)

# zone: 8 people wait at the bus stop (whitelist zone) for the whole sequence
spots = []
while len(spots) < 8:
    X, Z = rnd.uniform(-5.4, -1.9), rnd.uniform(9.2, 12.0)
    if replay.in_bus_stop(X, Z) and all(math.dist((X, Z), s) > 0.6 for s in spots):
        spots.append((X, Z))
wait = [{"idx": rnd.randrange(999), "flip": rnd.random() < .5} for _ in spots]
zone = []
for i in range(24):
    ag = [p for p in passers(rnd.randint(7, 9)) if not replay.in_bus_stop(p["X"], p["Z"])]
    ag += [{**m, "X": X + rnd.uniform(-.08, .08), "Z": Z + rnd.uniform(-.08, .08)} for m, (X, Z) in zip(wait, spots)]
    zone.append(ag)

F = {"gather": save_seq("gather", gather), "surge": save_seq("surge", surge), "pass": save_seq("pass", pss),
     "zone": save_seq("zone", zone)}
WZ = [{"name": "公交站候车区", "type": "white", "pts": replay.BUS_STOP}]
P = replay.PERIODS
manifest = {
    "coco": coco,
    "sequences": {
        "gather": {"title": "围聚：9 人陆续聚到同一处并停留", "frames": F["gather"], "start": "2026-12-18T16:05:00",
                   "cfg": {"zones": WZ, "periods": P}, "expect": "提示 1 次（围聚）"},
        "surge": {"title": "人数突增：20 秒内涌入 18 人", "frames": F["surge"], "start": "2026-12-18T16:05:00",
                  "cfg": {"zones": WZ, "periods": P}, "expect": "提示 1 次（人数突增）"},
        "pass": {"title": "路过人群和短暂停留（不应提示）", "frames": F["pass"], "start": "2026-12-18T16:05:00",
                 "cfg": {"zones": WZ, "periods": P}, "expect": "不提示"},
        "zone": {"title": "白名单区：公交站 8 人候车（不应提示）", "frames": F["zone"], "start": "2026-12-18T16:05:00",
                 "cfg": {"zones": WZ, "periods": P}, "expect": "不提示（删掉白名单区再跑会提示）"},
        "time": {"title": "白名单时段：同一段围聚发生在 16:32 放学接送时段", "frames": F["gather"], "start": "2026-12-18T16:32:00",
                 "cfg": {"zones": WZ, "periods": P}, "expect": "识别到但按白名单时段抑制"},
    },
    "license": "COCO val2017 图片：CC BY 4.0 等（见 COCO 官网 Terms of Use）；合成序列由 COCO 人物抠图粘贴到程序绘制的街景，画面标“合成示意”。",
}
(out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
print(len(coco), "coco;", {k: len(v) for k, v in F.items()})
