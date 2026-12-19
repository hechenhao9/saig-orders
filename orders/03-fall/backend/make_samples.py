"""Build #03 demo samples.

images/: public still images with known answers — Simuletic synthetic CCTV (CC BY 4.0, people lying after a
fall), DeZan fall dataset val split (MIT; fall / sitting / walking) and hand-labelled COCO val crops
(sitting, squatting).
seq/: a 30-second synthetic camera (one still per second, marked 合成示意): a person walks, then a person
lies on the ground from t=6 s; someone squats for 7 s and someone sits on a bench the whole time.
Expected: one alert at t = 6 + hold_s, nothing for the squat or the sitter.
"""
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
from saig import synth, vision  # noqa: E402

E = ROOT / "datasets" / "eval" / "fall"
out = HERE / "samples"
shutil.rmtree(out, ignore_errors=True)
(out / "images").mkdir(parents=True)
(out / "seq").mkdir()


def yolo_box(lab: Path, W, H, cls="0"):
    for ln in lab.read_text().splitlines():
        v = ln.split()
        if v and v[0] == cls:
            cx, cy, w, h = map(float, v[1:5])
            return [(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H]


items = []
for f in ("laying96.png", "laying72.png", "laying40.png", "laying13.png"):
    im = Image.open(E / "simuletic/images" / f).convert("RGB")
    im.thumbnail((1024, 1024))
    d = ImageDraw.Draw(im)
    d.rectangle([im.width - 300, im.height - 30, im.width, im.height], fill=(0, 0, 0))
    d.text((im.width - 292, im.height - 26), "合成图像 · Simuletic CC BY 4.0", font=vision.font(18), fill=(255, 255, 255))
    name = f"images/sim_{f.replace('.png', '.jpg')}"
    im.save(out / name, quality=90)
    items.append({"file": name, "truth": "有人倒地", "source": "Simuletic 合成 CCTV（CC BY 4.0）"})
for f, t in (("fall032.jpg", "有人倒地"), ("fall065.jpg", "有人倒地"), ("not fallen014.jpg", "坐着，未倒地"), ("not fallen009.jpg", "坐着，未倒地")):
    name = "images/dezan_" + f.replace(" ", "_")
    shutil.copy(E / "dezan/fall_dataset/images/val" / f, out / name)
    items.append({"file": name, "truth": t, "source": "DeZan fall-detection 验证集（MIT）"})
for f, t in (("coco229553_0.jpg", "蹲着，未倒地"), ("coco9891_3.jpg", "蹲着，未倒地"), ("coco78404_0.jpg", "坐着，未倒地")):
    shutil.copy(ROOT / "datasets/fall_hardneg" / f, out / "images" / f)
    items.append({"file": "images/" + f, "truth": t, "source": "COCO val2017（CC BY 4.0），人工标注"})

# --- synthetic 30-second camera ---------------------------------------------------------------
sim = Image.open(E / "simuletic/images/laying96.png").convert("RGB")
lying = sim.crop([int(v) for v in yolo_box(E / "simuletic/labels/laying96.txt", *sim.size)])
lying = lying.resize((300, int(300 * lying.height / lying.width)))
walker = synth.pool("person")[3]
walker = walker.resize((int(230 * walker.width / walker.height), 230))
squat = Image.open(ROOT / "datasets/fall_hardneg/coco9891_3.jpg").convert("RGB")
squat = squat.resize((int(170 * squat.width / squat.height), 170))
sitter = Image.open(ROOT / "datasets/fall_hardneg/coco78404_0.jpg").convert("RGB")
sitter = sitter.resize((int(190 * sitter.width / sitter.height), 190))
bg = synth.background(5)
frames = []
for t in range(30):
    im = bg.copy()
    im.paste(sitter, (90, 640 - sitter.height))
    if t < 6:
        im.paste(walker, (420 + 60 * t, 660 - walker.height))
    else:
        im.paste(lying, (720, 670 - lying.height))
    if 8 <= t < 15:
        im.paste(squat, (1020, 600 - squat.height))
    d = ImageDraw.Draw(im)
    d.rectangle([im.width - 380, im.height - 34, im.width, im.height], fill=(0, 0, 0))
    d.text((im.width - 372, im.height - 30), "合成示意 · 公开图片拼贴", font=vision.font(22), fill=(255, 255, 255))
    d.text((16, 12), f"2026-12-19 14:{t // 60:02d}:{t % 60:02d}  广场东侧", font=vision.font(22), fill=(255, 255, 255))
    name = f"seq/{t:02d}.jpg"
    im.save(out / name, quality=90)
    frames.append({"file": name, "t": t})

manifest = {"images": items, "sequence": {"title": "30 秒合成画面：路人倒地、旁人下蹲 7 秒、长椅上有人坐着",
                                          "frames": frames, "truth": {"fall_at": 6}},
            "license": "Simuletic 合成 CCTV 样本 CC BY 4.0；DeZan fall-detection MIT；COCO val2017 CC BY 4.0。"}
(out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
print(len(items), "images,", len(frames), "frames")
