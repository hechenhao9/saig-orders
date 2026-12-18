"""可选：重新生成 #20 的 AI 示意图（店主自己拍了照片就不需要跑这个）。

模型：Stability AI sd-turbo（Stability AI Community License；年收入 100 万美元以下可免费商用，商用需在
https://stability.ai/community-license 登记）+ Real-ESRGAN x4（BSD-3-Clause）放大到 2048 像素。
运行需额外安装：pip install torch diffusers transformers accelerate（店里日常使用的后台不需要这些）。
用法：python tools/gen20_images.py <sd-turbo 目录> <RealESRGAN_x4.pth> [每个提示词出几张，默认 4]
输出：orders/20-poster/assets/ai/<槽位>.jpg，已写入显式角标以外的隐式标识（EXIF + XMP，GB 45438-2025）。
显式「AI生成」角标在排版时按图片所在位置加，所以素材本身不烧角标，避免裁切后角标丢失。
"""
import sys
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orders" / "20-poster"))
import o20_aigc  # noqa: E402

OUT = ROOT / "orders" / "20-poster" / "assets" / "ai"
NEG = "text, letters, watermark, logo, signature, people, face, person, blurry, deformed, lowres"
PROMPTS = {
    "hero": "overhead close-up food photo of a bowl of Chinese zhajiang noodles, thick handmade wheat noodles topped with "
            "glossy dark minced pork soybean sauce and bright orange fish roe, julienned cucumber, bean sprouts, rustic "
            "ceramic bowl on dark wooden table, warm window light, appetizing, shallow depth of field",
    "mix": "close-up food photo, chopsticks lifting thick wheat noodles coated in dark brown bean sauce with orange fish roe "
           "above a ceramic bowl, steam, warm light, appetizing",
    "sides": "top view food photo of small plates on a wooden table: smashed cucumber salad, two braised soy eggs cut in "
             "half, sliced braised dried tofu, a glass of dark red plum drink with ice, Chinese noodle shop, warm light",
    "storefront": "photo of a small traditional Chinese noodle shop on an old street at dusk, wooden facade, warm paper "
                  "lanterns, glowing windows, steam, cozy, no people, no readable signs",
    "interior": "photo of a cozy small Chinese noodle restaurant interior, wooden tables and benches, warm pendant lights, "
                "open kitchen with steam in background, empty, no people",
    "bowl2": "minimal top-down food photo of a white bowl of zhajiang noodles with orange fish roe and cucumber strips, "
             "pair of wooden chopsticks, beige linen cloth, soft daylight, clean composition",
}


class RDB(nn.Module):
    def __init__(self, nf=64, gc=32):
        super().__init__()
        self.conv1 = nn.Conv2d(nf, gc, 3, 1, 1)
        self.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
        self.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1)
        self.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
        self.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1)
        self.lrelu = nn.LeakyReLU(0.2, True)

    def forward(self, x):
        x1 = self.lrelu(self.conv1(x))
        x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
        x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
        x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
        x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
        return x5 * 0.2 + x


class RRDB(nn.Module):
    def __init__(self, nf=64):
        super().__init__()
        self.rdb1, self.rdb2, self.rdb3 = RDB(nf), RDB(nf), RDB(nf)

    def forward(self, x):
        return self.rdb3(self.rdb2(self.rdb1(x))) * 0.2 + x


class RRDBNet(nn.Module):
    def __init__(self, nb=23, nf=64):
        super().__init__()
        self.conv_first = nn.Conv2d(3, nf, 3, 1, 1)
        self.body = nn.Sequential(*[RRDB(nf) for _ in range(nb)])
        self.conv_body = nn.Conv2d(nf, nf, 3, 1, 1)
        self.conv_up1 = nn.Conv2d(nf, nf, 3, 1, 1)
        self.conv_up2 = nn.Conv2d(nf, nf, 3, 1, 1)
        self.conv_hr = nn.Conv2d(nf, nf, 3, 1, 1)
        self.conv_last = nn.Conv2d(nf, 3, 3, 1, 1)
        self.lrelu = nn.LeakyReLU(0.2, True)

    def forward(self, x):
        f = self.conv_first(x)
        f = f + self.conv_body(self.body(f))
        f = self.lrelu(self.conv_up1(F.interpolate(f, scale_factor=2, mode="nearest")))
        f = self.lrelu(self.conv_up2(F.interpolate(f, scale_factor=2, mode="nearest")))
        return self.conv_last(self.lrelu(self.conv_hr(f)))


def load_esrgan(path):
    sd = torch.load(path, map_location="cpu")
    for k in ("params_ema", "params"):
        if k in sd:
            sd = sd[k]
    net = RRDBNet()
    net.load_state_dict(sd, strict=True)
    return net.eval()


@torch.no_grad()
def upscale(net, img: Image.Image, tile=256) -> Image.Image:
    import numpy as np
    x = torch.from_numpy(np.asarray(img.convert("RGB"), dtype="float32") / 255).permute(2, 0, 1)[None]
    _, _, h, w = x.shape
    out = torch.zeros(1, 3, h * 4, w * 4)
    pad = 16
    for y0 in range(0, h, tile):
        for x0 in range(0, w, tile):
            ya, yb = max(0, y0 - pad), min(h, y0 + tile + pad)
            xa, xb = max(0, x0 - pad), min(w, x0 + tile + pad)
            o = net(x[:, :, ya:yb, xa:xb])
            oy, ox = (y0 - ya) * 4, (x0 - xa) * 4
            th, tw = min(tile, h - y0) * 4, min(tile, w - x0) * 4
            out[:, :, y0 * 4:y0 * 4 + th, x0 * 4:x0 * 4 + tw] = o[:, :, oy:oy + th, ox:ox + tw]
    arr = (out[0].clamp(0, 1).permute(1, 2, 0).numpy() * 255).round().astype("uint8")
    return Image.fromarray(arr)


def main():
    from diffusers import AutoPipelineForText2Image
    sd_dir, esr, n = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 4
    only = sys.argv[4].split(",") if len(sys.argv) > 4 else list(PROMPTS)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    pipe = AutoPipelineForText2Image.from_pretrained(sd_dir, torch_dtype=torch.float32, variant="fp16")
    cand = OUT / "_candidates"
    cand.mkdir(parents=True, exist_ok=True)
    for slot in only:
        for s in range(n):
            g = torch.Generator().manual_seed(1000 + s)
            im = pipe(PROMPTS[slot], negative_prompt=NEG, num_inference_steps=4, guidance_scale=0.0,
                      height=512, width=512, generator=g).images[0]
            im.save(cand / f"{slot}_{s}.png")
            print("generated", slot, s, flush=True)
    if esr != "-":
        net = load_esrgan(esr)
        picks = dict(a.split("=") for a in (sys.argv[5].split(",") if len(sys.argv) > 5 else []))
        for slot in only:
            src = cand / f"{slot}_{picks.get(slot, 0)}.png"
            big = upscale(net, Image.open(src))
            o20_aigc.save_jpeg(big, OUT / f"{slot}.jpg", o20_aigc.meta("sd-turbo + Real-ESRGAN x4", slot))
            print("upscaled", slot, big.size, flush=True)


if __name__ == "__main__":
    main()
