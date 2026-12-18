"""Product mockups rendered with Pillow from the trimmed print preview (postcard / tote bag / fridge magnet)."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

PX_PER_MM = 5.0


def _noise_bg(w, h, c0, c1, amount=6, seed=1):
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, h)[:, None, None]
    base = np.array(c0, float) * (1 - y) + np.array(c1, float) * y
    arr = np.broadcast_to(base, (h, w, 3)).copy()
    arr += rng.normal(0, amount, (h, w, 1))
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def _shadow(size, box, radius, blur, alpha=110, offset=(0, 10)):
    sh = Image.new("L", size, 0)
    d = ImageDraw.Draw(sh)
    x0, y0, x1, y1 = box
    d.rounded_rectangle((x0 + offset[0], y0 + offset[1], x1 + offset[0], y1 + offset[1]), radius, fill=alpha)
    return sh.filter(ImageFilter.GaussianBlur(blur))


def _paste_shadowed(bg, img, xy, radius=0, blur=18, alpha=110, offset=(0, 12)):
    x, y = xy
    sh = _shadow(bg.size, (x, y, x + img.width, y + img.height), radius, blur, alpha, offset)
    dark = Image.new("RGB", bg.size, (40, 30, 25))
    bg.paste(dark, (0, 0), sh)
    mask = None
    if radius:
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    bg.paste(img, (x, y), mask)


def postcard(art: Image.Image, back_note: str = "") -> Image.Image:
    W, H = 1400, 1000
    bg = _noise_bg(W, H, (214, 199, 176), (196, 178, 152), 5)
    cw = int(148 * PX_PER_MM * 1.25)
    card = art.convert("RGB").resize((cw, int(cw * 100 / 148)), Image.LANCZOS)
    # back of a second card (address side), behind
    back = Image.new("RGB", card.size, (250, 247, 240))
    d = ImageDraw.Draw(back)
    bw, bh = back.size
    d.line((bw * 0.55, bh * 0.12, bw * 0.55, bh * 0.88), fill=(190, 180, 168), width=3)
    for k in range(4):
        y = bh * (0.5 + k * 0.1)
        d.line((bw * 0.6, y, bw * 0.92, y), fill=(200, 190, 178), width=2)
    d.rectangle((bw * 0.8, bh * 0.1, bw * 0.92, bh * 0.3), outline=(190, 180, 168), width=3)
    for k in range(6):
        x = bw * 0.06 + k * bw * 0.045
        d.rectangle((x, bh * 0.08, x + bw * 0.035, bh * 0.08 + bw * 0.035), outline=(200, 120, 100), width=2)
    back_r = back.rotate(7, expand=True, resample=Image.BICUBIC, fillcolor=None)
    mask_b = Image.new("L", back.size, 255).rotate(7, expand=True, resample=Image.BICUBIC)
    card_r = card.rotate(-4, expand=True, resample=Image.BICUBIC)
    mask_c = Image.new("L", card.size, 255).rotate(-4, expand=True, resample=Image.BICUBIC)
    for im, m, (x, y) in ((back_r, mask_b, (W - back_r.width - 60, 40)), (card_r, mask_c, ((W - card_r.width) // 2 - 50, (H - card_r.height) // 2 + 40))):
        sh = Image.new("L", bg.size, 0)
        sh.paste(m.filter(ImageFilter.GaussianBlur(1)), (x + 8, y + 16))
        sh = sh.filter(ImageFilter.GaussianBlur(16)).point(lambda v: int(v * 0.45))
        bg.paste(Image.new("RGB", bg.size, (50, 35, 25)), (0, 0), sh)
        bg.paste(im, (x, y), m)
    return bg


def tote(art: Image.Image) -> Image.Image:
    W, H = 1200, 1400
    bg = _noise_bg(W, H, (226, 222, 214), (206, 200, 190), 4)
    k = 2.3  # px per mm for the bag
    bw, bh = int(380 * k), int(420 * k)
    bx, by = (W - bw) // 2, H - bh - 90
    fabric = _noise_bg(bw, bh, (240, 232, 214), (232, 222, 202), 9, seed=3)
    # weave: faint horizontal + vertical lines
    a = np.asarray(fabric).astype(float)
    a[::3] *= 0.975
    a[:, ::3] *= 0.98
    fabric = Image.fromarray(a.clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(bg)
    # one strap handle (back one darker, slightly offset), each attached at 28 % / 72 % of the width
    hw = int(26 * k)
    x0, x1 = bx + bw * 0.26, bx + bw * 0.74
    for dx, dy, col in ((14, -6, (206, 196, 176)), (0, 0, (228, 219, 199))):
        box = (x0 + dx, by - bh * 0.36 + dy, x1 + dx, by + bh * 0.42 + dy)
        d.arc(box, 180, 360, fill=col, width=hw)
        d.arc(box, 180, 360, fill=(190, 178, 156), width=2)
        d.arc((box[0] + hw, box[1] + hw, box[2] - hw, box[3] - hw), 180, 360, fill=(190, 178, 156), width=2)
    _paste_shadowed(bg, fabric, (bx, by), radius=6, blur=24, alpha=90, offset=(0, 14))
    pw, ph = int(240 * k), int(280 * k)
    pr = art.convert("RGB").resize((pw, ph), Image.LANCZOS)
    px, py = bx + (bw - pw) // 2, by + int(70 * k)
    region = bg.crop((px, py, px + pw, py + ph))
    # ink sits in the cloth: multiply with fabric texture, slight softening
    printed = ImageChops.multiply(pr.filter(ImageFilter.GaussianBlur(0.6)), region.point(lambda v: min(255, int(v * 1.08))))
    bg.paste(printed, (px, py))
    d = ImageDraw.Draw(bg)
    d.line((bx + 10, by + 22, bx + bw - 10, by + 22), fill=(205, 194, 172), width=2)  # hem stitch
    return bg


def magnet(art: Image.Image) -> Image.Image:
    W, H = 1200, 900
    bg = _noise_bg(W, H, (238, 240, 242), (220, 224, 228), 2)
    mw = int(70 * 9)
    mh = int(mw * 50 / 70)
    r = int(4 * 9)
    im = art.convert("RGB").resize((mw, mh), Image.LANCZOS)
    # acrylic gloss: diagonal soft highlight
    gl = Image.new("L", im.size, 0)
    ImageDraw.Draw(gl).polygon([(0, 0), (mw * 0.45, 0), (mw * 0.15, mh), (0, mh)], fill=40)
    gl = gl.filter(ImageFilter.GaussianBlur(30))
    im.paste(Image.new("RGB", im.size, (255, 255, 255)), (0, 0), gl)
    x, y = (W - mw) // 2, (H - mh) // 2
    edge = Image.new("RGB", (mw, mh), (190, 196, 200))
    _paste_shadowed(bg, edge, (x + 4, y + 6), radius=r, blur=20, alpha=120, offset=(6, 16))
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mw - 1, mh - 1), r, fill=255)
    bg.paste(im, (x, y), mask)
    ImageDraw.Draw(bg).rounded_rectangle((x, y, x + mw - 1, y + mh - 1), r, outline=(255, 255, 255), width=2)
    return bg


RENDER = {"postcard": postcard, "tote": tote, "magnet": magnet}
