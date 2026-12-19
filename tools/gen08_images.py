"""Generate the #08 (and, with a third argument 04, the #04) test images with SD-Turbo (Stability AI, non-commercial research licence), labelled "AI生成".

Every picture carries a visible "AI生成" mark in the corner (GB 45438-2025 style). These are *only* test images —
no real people, no real surveillance footage. python tools/gen08_images.py /path/to/sd-turbo [per_prompt]
"""
import json
import sys
from pathlib import Path

import torch
from diffusers import AutoPipelineForText2Image
from PIL import ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "common"))
from saig import vision  # noqa: E402

OUT = ROOT / "orders" / "08-cover" / "samples" / "gen"
P = "high angle cctv security camera photo, full body, "
SETS = {
    "全脸遮挡": [P + "a man wearing a black balaclava ski mask covering his whole face, standing on a city sidewalk",
               P + "a person wearing a full face white halloween mask, standing still in a shopping street",
               P + "a person whose face is completely wrapped with a dark scarf and hood, only eyes visible, standing on a street"],
    "超大件包裹": [P + "a man carrying a huge woven plastic sack on his shoulder, walking on a street",
               P + "a person carrying a very large cardboard box in both arms, on a sidewalk",
               P + "a person dragging an oversized bundle wrapped in black plastic, on a plaza"],
    "汉服": [P + "a young woman wearing traditional chinese hanfu dress with hair ornaments, walking on an old street"],
    "cosplay": [P + "a cosplayer in a colorful anime costume and bright wig, posing on a street"],
    "帽子口罩": [P + "a man wearing a baseball cap and a blue surgical face mask, walking on a sidewalk"],
    "墨镜": [P + "a woman wearing sunglasses and a sun hat, walking in a shopping street"],
    "头盔": [P + "a delivery rider wearing a motorcycle helmet, standing next to an electric scooter"],
    "普通背包": [P + "a student with a normal backpack walking on a sidewalk"],
    "行李箱": [P + "a traveler pulling a normal rolling suitcase at a station entrance"],
}
SETS04 = {
    "打架": [P + "two men fighting violently on a street, one punching the other, aggressive brawl",
           P + "a group of people in a violent fight in a parking lot, kicking and punching",
           P + "two people grappling and hitting each other near a subway entrance, violent conflict"],
    "拥抱": [P + "two friends hugging warmly on a sidewalk"],
    "跳舞": [P + "a group of people dancing together in a public square"],
    "打闹": [P + "two children playing and chasing each other happily in a park, laughing"],
    "表演": [P + "two martial arts performers doing a staged kung fu show on a stage in front of an audience"],
    "正常": [P + "people walking normally through a shopping street"],
}
NEG = ", blurry face, deformed, text, watermark"


def main():
    global OUT, SETS
    src = sys.argv[1]
    per = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    if len(sys.argv) > 3 and sys.argv[3] == "04":
        OUT, SETS = ROOT / "orders" / "04-fight" / "samples" / "gen", SETS04
    torch.set_num_threads(4)
    pipe = AutoPipelineForText2Image.from_pretrained(src, torch_dtype=torch.float32, variant="fp16")
    OUT.mkdir(parents=True, exist_ok=True)
    man = []
    for label, prompts in SETS.items():
        k = 0
        for pi, pr in enumerate(prompts):
            for s in range(per):
                f = OUT / f"{label}_{pi}_{s}.jpg"
                if not f.exists():
                    g = torch.Generator().manual_seed(1000 * pi + s)
                    im = pipe(pr, num_inference_steps=1, guidance_scale=0.0, height=512, width=512, generator=g).images[0]
                    d = ImageDraw.Draw(im)
                    fo = vision.font(28)
                    d.rectangle([im.width - 112, im.height - 40, im.width, im.height], fill=(0, 0, 0))
                    d.text((im.width - 104, im.height - 37), "AI生成", font=fo, fill=(255, 255, 255))
                    im.save(f, quality=90)
                man.append({"file": f"gen/{f.name}", "truth": label, "prompt": pr,
                            "positive": label in ("全脸遮挡", "超大件包裹", "打架"), "source": "SD-Turbo 生成（AI生成，已加标识）"})
                k += 1
                print(label, k, flush=True)
    (OUT.parent / "gen.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
