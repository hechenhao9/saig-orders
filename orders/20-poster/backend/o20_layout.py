"""A tiny layout engine: one list of drawing operations renders to both a print-resolution bitmap (Pillow) and an
editable SVG source file. Every text and image placement is recorded so the pre-flight checks can verify sizes,
safe margins and AI labels from the same data that produced the pixels.

Units: millimetres for print documents (300 dpi), pixels for social images (scale 1).
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[3]
FONTS = ROOT / "common" / "shop" / "fonts"
FONT_FILES = {"sans": "NotoSansSC.ttf", "serif": "NotoSerifSC.ttf", "brush": "MaShanZheng.ttf",
              "round": "ZCOOLXiaoWei.ttf"}
FONT_FAMILY = {"sans": "Noto Sans SC", "serif": "Noto Serif SC", "brush": "Ma Shan Zheng", "round": "ZCOOL XiaoWei"}
AI_BADGE = "AI生成"


@lru_cache(maxsize=256)
def font(kind: str, px: int, weight: int = 400) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONTS / FONT_FILES[kind]), max(1, int(px)))
    if kind in ("sans", "serif"):
        lo = 100 if kind == "sans" else 200
        f.set_variation_by_axes([max(lo, min(900, weight))])
    return f


def hex2rgb(h: str) -> tuple:
    h = h.lstrip("#")
    if len(h) == 8:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


@dataclass
class Doc:
    w: float                     # full canvas incl. bleed, in units
    h: float
    scale: float                 # px per unit
    bleed: float = 0.0
    bg: str = "#ffffff"
    name: str = ""
    kind: str = "print"          # print | social
    safe: float = 0.0            # inset from the canvas edge that badges must respect
    ops: list = field(default_factory=list)
    texts: list = field(default_factory=list)   # placed text records for checks
    images: list = field(default_factory=list)  # placed image records for checks

    # ---- trim / safe area helpers ----
    @property
    def trim(self):
        return (self.bleed, self.bleed, self.w - self.bleed, self.h - self.bleed)

    def px(self, v: float) -> int:
        return int(round(v * self.scale))

    # ---- drawing ops ----
    def rect(self, x, y, w, h, fill, r=0, stroke=None, sw=0):
        self.ops.append(("rect", x, y, w, h, fill, r, stroke, sw))

    def line(self, x1, y1, x2, y2, color, sw):
        self.ops.append(("line", x1, y1, x2, y2, color, sw))

    def circle(self, cx, cy, r, fill, stroke=None, sw=0):
        self.ops.append(("circle", cx, cy, r, fill, stroke, sw))

    def image(self, src, x, y, w, h, ai=False, r=0, label_pos="br", badge_size=None, focus=(0.5, 0.5),
              shade=0.0, shade_top=0.0, shade_color=None):
        """Place an image (cover-fit). ai=True adds the visible 「AI生成」 badge inside the image's corner."""
        self.ops.append(("image", src, x, y, w, h, r, focus, (shade, shade_top, shade_color or self.bg)))
        rec = {"x": x, "y": y, "w": w, "h": h, "ai": ai, "src": str(src), "badge": None}
        if ai:
            bs = badge_size or max(min(w, h) * 0.045, 6 if self.kind == "print" else 26)
            pad = bs * 0.45
            tw = bs * 3.3
            ix0, iy0 = max(x, self.safe), max(y, self.safe)
            ix1, iy1 = min(x + w, self.w - self.safe), min(y + h, self.h - self.safe)
            bx = ix1 - tw - pad * 2.2 if "r" in label_pos else ix0 + pad * 1.2
            by = iy1 - bs - pad * 2.4 if "b" in label_pos else iy0 + pad * 1.2
            self.rect(bx, by, tw + pad * 1.6, bs + pad * 1.2, "#000000a6", r=bs * 0.25)
            self.text(bx + pad * 0.8, by + pad * 0.6, AI_BADGE, "sans", bs, "#ffffff", weight=500, role="ai_badge")
            rec["badge"] = {"x": bx, "y": by, "size": bs}
        self.images.append(rec)

    def qr(self, data: str, x, y, size, fg="#2a1d14", bg="#ffffff"):
        self.ops.append(("qr", data, x, y, size, fg, bg))

    def text(self, x, y, s, kind="sans", size=10, fill="#000000", weight=400, anchor="l", max_w=None, lh=1.35,
             role="body", spacing=0.0, max_lines=None) -> float:
        """Draw text with top-left (or top-centre/right) at x,y; wraps to max_w. Returns the y below the block."""
        lines = self.wrap(s, kind, size, weight, max_w, spacing)
        if max_lines:
            lines = lines[:max_lines]
        cy = y
        for ln in lines:
            lw = self.measure(ln, kind, size, weight, spacing)
            lx = x - lw / 2 if anchor == "m" else x - lw if anchor == "r" else x
            self.ops.append(("text", lx, cy, ln, kind, size, fill, weight, spacing))
            self.texts.append({"x": lx, "y": cy, "w": lw, "h": size, "text": ln, "size": size, "role": role})
            cy += size * lh
        return cy

    def ctext(self, cx, cy, s, kind="sans", size=10, fill="#000000", weight=400, role="body"):
        """Text centred on (cx, cy) both ways — for labels inside circles and seals."""
        w = self.measure(s, kind, size, weight)
        self.ops.append(("ctext", cx, cy, s, kind, size, fill, weight))
        self.texts.append({"x": cx - w / 2, "y": cy - size / 2, "w": w, "h": size, "text": s, "size": size,
                           "role": role})

    def vtext(self, x, y, s, kind="brush", size=20, fill="#000", gap=1.05, role="title"):
        """Vertical (top-to-bottom) text, one character per row — for calligraphy titles."""
        cy = y
        for ch in s:
            self.text(x, cy, ch, kind, size, fill, anchor="m", role=role)
            cy += size * gap
        return cy

    # ---- measuring ----
    def measure(self, s, kind, size, weight=400, spacing=0.0) -> float:
        f = font(kind, self.px(size), weight)
        w = f.getlength(s) / self.scale
        return w + spacing * size * max(0, len(s) - 1)

    def wrap(self, s, kind, size, weight=400, max_w=None, spacing=0.0) -> list[str]:
        out = []
        for para in str(s).split("\n"):
            if not max_w or self.measure(para, kind, size, weight, spacing) <= max_w:
                out.append(para)
                continue
            cur = ""
            for ch in para:
                if self.measure(cur + ch, kind, size, weight, spacing) > max_w and cur:
                    # keep closing punctuation on the same line
                    if ch in "，。、！？；：）」』”》,.!?;:)":
                        cur += ch
                        continue
                    out.append(cur)
                    cur = ch
                else:
                    cur += ch
            if cur:
                out.append(cur)
        return out

    # ---- render to bitmap ----
    def render(self) -> Image.Image:
        W, H = self.px(self.w), self.px(self.h)
        im = Image.new("RGB", (W, H), hex2rgb(self.bg)[:3])
        for op in self.ops:
            getattr(self, "_r_" + op[0])(im, *op[1:])
        return im

    def _r_rect(self, im, x, y, w, h, fill, r, stroke, sw):
        x0, y0, x1, y1 = self.px(x), self.px(y), self.px(x + w), self.px(y + h)
        col = hex2rgb(fill) if fill else None
        if col and len(col) == 4:  # translucent: draw on a small overlay of the box only
            ov = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
            ImageDraw.Draw(ov).rounded_rectangle([0, 0, x1 - x0 - 1, y1 - y0 - 1], radius=self.px(r), fill=col)
            im.paste(ov, (x0, y0), ov)
            col = None
        if col or stroke:
            ImageDraw.Draw(im).rounded_rectangle([x0, y0, x1 - 1, y1 - 1], radius=self.px(r), fill=col,
                                                 outline=hex2rgb(stroke)[:3] if stroke else None,
                                                 width=max(1, self.px(sw)) if stroke else 0)

    def _r_line(self, im, x1, y1, x2, y2, color, sw):
        ImageDraw.Draw(im).line([self.px(x1), self.px(y1), self.px(x2), self.px(y2)], fill=hex2rgb(color)[:3],
                                width=max(1, self.px(sw)))

    def _r_circle(self, im, cx, cy, r, fill, stroke, sw):
        ImageDraw.Draw(im).ellipse([self.px(cx - r), self.px(cy - r), self.px(cx + r), self.px(cy + r)],
                                   fill=hex2rgb(fill)[:3] if fill else None,
                                   outline=hex2rgb(stroke)[:3] if stroke else None,
                                   width=max(1, self.px(sw)) if stroke else 0)

    def _r_image(self, im, src, x, y, w, h, r, focus, shade):
        pic = load_image(src)
        bw, bh = self.px(w), self.px(h)
        pic = ImageOps.fit(pic, (bw, bh), Image.LANCZOS, centering=focus)
        sb, st, sc = shade if isinstance(shade, tuple) else (shade, 0.0, self.bg)
        if sb or st:
            # darken the bottom (from 45 % height, eased) and optionally the top, towards the page colour
            col = []
            for i in range(256):
                t = i / 255
                b = max(0.0, (t - 0.45) / 0.55) ** 1.6 * sb
                tp = max(0.0, (0.28 - t) / 0.28) ** 1.4 * st
                col.append(int(min(1.0, b + tp) * 255))
            grad = Image.linear_gradient("L").resize((bw, bh)).point(col)
            dark = Image.new("RGB", (bw, bh), hex2rgb(sc)[:3])
            pic = Image.composite(dark, pic, grad)
        mask = None
        if r:
            mask = Image.new("L", (bw, bh), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=self.px(r), fill=255)
        im.paste(pic, (self.px(x), self.px(y)), mask)

    def _r_qr(self, im, data, x, y, size, fg, bg):
        q = qr_image(data, self.px(size), fg, bg)
        im.paste(q, (self.px(x), self.px(y)))

    def _r_text(self, im, x, y, s, kind, size, fill, weight, spacing):
        f = font(kind, self.px(size), weight)
        col = hex2rgb(fill)[:3]
        d = ImageDraw.Draw(im)
        if not spacing:
            d.text((self.px(x), self.px(y)), s, font=f, fill=col, anchor="la")
            return
        cx = x
        for ch in s:
            d.text((self.px(cx), self.px(y)), ch, font=f, fill=col, anchor="la")
            cx += f.getlength(ch) / self.scale + spacing * size

    def _r_ctext(self, im, cx, cy, s, kind, size, fill, weight):
        f = font(kind, self.px(size), weight)
        ImageDraw.Draw(im).text((self.px(cx), self.px(cy)), s, font=f, fill=hex2rgb(fill)[:3], anchor="mm")

    # ---- editable SVG source ----
    def svg(self, image_px: int = 1600) -> str:
        u = "mm" if self.kind == "print" else "px"
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
               f'width="{self.w}{u}" height="{self.h}{u}" viewBox="0 0 {self.w} {self.h}">',
               f'<rect width="{self.w}" height="{self.h}" fill="{self.bg}"/>']
        n = 0
        for op in self.ops:
            k = op[0]
            if k == "rect":
                _, x, y, w, h, fill, r, stroke, sw = op
                out.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r:.2f}" '
                           f'fill="{_svgc(fill)}"{_svgo(fill)}' +
                           (f' stroke="{stroke}" stroke-width="{sw}"' if stroke else "") + "/>")
            elif k == "line":
                _, x1, y1, x2, y2, c, sw = op
                out.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{c}" stroke-width="{sw}"/>')
            elif k == "circle":
                _, cx, cy, r, fill, stroke, sw = op
                out.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="{_svgc(fill) if fill else "none"}"' +
                           (f' stroke="{stroke}" stroke-width="{sw}"' if stroke else "") + "/>")
            elif k == "image":
                _, src, x, y, w, h, r, focus, shade = op
                n += 1
                pic = ImageOps.fit(load_image(src), (int(image_px * w / max(w, h)), int(image_px * h / max(w, h))),
                                   Image.LANCZOS, centering=focus)
                buf = io.BytesIO()
                pic.convert("RGB").save(buf, "JPEG", quality=85)
                clip = ""
                if r:
                    out.append(f'<clipPath id="c{n}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}"/></clipPath>')
                    clip = f' clip-path="url(#c{n})"'
                out.append(f'<image x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" preserveAspectRatio="none"'
                           f'{clip} xlink:href="data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"/>')
            elif k == "qr":
                _, data, x, y, size, fg, bg = op
                q = qr_image(data, 600, fg, bg)
                buf = io.BytesIO()
                q.save(buf, "PNG")
                out.append(f'<image x="{x}" y="{y}" width="{size}" height="{size}" '
                           f'xlink:href="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>')
            elif k == "ctext":
                _, cx, cy, s_, kind, size, fill, weight = op
                from xml.sax.saxutils import escape
                out.append(f'<text x="{cx:.2f}" y="{cy:.2f}" text-anchor="middle" dominant-baseline="central" '
                           f'font-family="{FONT_FAMILY[kind]}" font-size="{size:.2f}" font-weight="{weight}" '
                           f'fill="{_svgc(fill)}">{escape(s_)}</text>')
            elif k == "text":
                _, x, y, s, kind, size, fill, weight, spacing = op
                from xml.sax.saxutils import escape
                out.append(f'<text x="{x:.2f}" y="{y + size * 0.88:.2f}" font-family="{FONT_FAMILY[kind]}" '
                           f'font-size="{size:.2f}" font-weight="{weight}" fill="{_svgc(fill)}"{_svgo(fill)}' +
                           (f' letter-spacing="{spacing * size:.2f}"' if spacing else "") + f'>{escape(s)}</text>')
        out.append("</svg>")
        return "\n".join(out)


def _svgc(c):
    return c[:7] if c and c.startswith("#") else (c or "none")


def _svgo(c):
    if c and c.startswith("#") and len(c) == 9:
        return f' fill-opacity="{int(c[7:9], 16) / 255:.2f}"'
    return ""


@lru_cache(maxsize=32)
def load_image(src) -> Image.Image:
    im = Image.open(src)
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


@lru_cache(maxsize=16)
def qr_image(data: str, px: int, fg: str, bg: str) -> Image.Image:
    import qrcode
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2, box_size=10)
    q.add_data(data)
    q.make(fit=True)
    im = q.make_image(fill_color=hex2rgb(fg)[:3], back_color=hex2rgb(bg)[:3]).convert("RGB")
    return im.resize((px, px), Image.NEAREST)


def soft_shadow(im: Image.Image, radius: int) -> Image.Image:
    return im.filter(ImageFilter.GaussianBlur(radius))
