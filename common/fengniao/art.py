"""Design drafts (设计稿初稿) for every printed point, drawn from the brief: title, date, colours, style.

They feed the 3D render (#26), the on-site comparison (#28) and the print files (#29). A designer replaces
them with final art by uploading over the same 物料编号; the size always follows the size table.
"""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .fonts import fit, font

# minimum effective resolution by print process (dpi at 1:1); used by #29's check too
DPI_MIN = {"喷绘": 25, "写真": 72, "印刷": 250}
DPI_GEN = {"喷绘": 30, "写真": 100, "印刷": 300}


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _lum(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def texts_for(kind: str, name: str, brief: dict) -> dict:
    title = brief.get("title") or "活动主视觉标题"
    date = brief.get("date") or ""
    place = brief.get("place") or brief.get("venue_name") or ""
    sub = " · ".join(x for x in (date, place) if x)
    base = {"title": title, "sub": sub, "tag": brief.get("type_name", "")}
    if kind == "signwall":
        return {**base, "kicker": "签到 · 合影留念", "foot": "WELCOME"}
    if kind == "rollup" and "舞台" in name:
        return {**base, "kicker": "活动议程", "foot": "扫码查看完整议程", "qr": True}
    if kind == "rollup":
        return {**base, "kicker": "欢迎莅临", "foot": "签到处请向前"}
    if kind == "xbanner":
        return {**base, "kicker": "活动现场", "foot": "请由此进入会场"}
    if kind == "guide":
        what = "茶歇区" if "茶歇" in name else "签到处" if "签到" in name else "会场"
        return {**base, "kicker": what, "arrow": True, "foot": title}
    if kind == "floor":
        return {**base, "kicker": "欢迎光临", "foot": "WELCOME"}
    if kind == "flag":
        return {**base, "kicker": brief.get("style", "") + "之夜" if brief.get("type") == "banquet" else "共创未来", "foot": ""}
    if kind == "tablecard":
        return {**base, "kicker": "嘉宾席", "foot": "VIP"}
    if kind == "badge":
        return {**base, "kicker": "嘉宾 GUEST", "foot": "姓名 ____________", "badge": True}
    return {**base, "kicker": "", "foot": ""}


def background(w, h, c1, c2, style, seed=0) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = (xx / max(w, 1) * 0.6 + yy / max(h, 1) * 0.4)
    a, b = np.array(c1, np.float32), np.array(_mix(c1, (0, 0, 0), 0.55), np.float32)
    if style in ("国潮", "喜庆"):
        b = np.array(_mix(c1, (60, 0, 0), 0.5), np.float32)
    arr = a * (1 - t[..., None]) + b * t[..., None]
    img = Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")
    g = ImageDraw.Draw(img, "RGBA")
    m = min(w, h)
    rnd = random.Random(seed)
    acc = c2 + (70,)
    if style in ("科技", "未来", "商务", "极简", "简约"):
        step = max(6, m // 18)
        for x in range(0, w, step):
            for y in range(0, h, step):
                if rnd.random() < 0.35:
                    r = max(1, m // 260)
                    g.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 60))
        for k in range(7):
            x0 = rnd.randint(-w // 3, w)
            g.line([(x0, h), (x0 + h, 0)], fill=c2 + (40 + k * 8,), width=max(1, m // 90))
        cx, cy = int(w * 0.78), int(h * 0.3)
        for k in range(6):
            r = int(m * (0.18 + k * 0.11))
            g.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 50 - k * 6), width=max(1, m // 160))
    else:  # 国潮 / 喜庆 / others: layered arcs like waves and a gold frame
        for row in range(5):
            r = int(m * 0.16)
            y = h - row * r * 0.75
            for i in range(-1, int(w / r) + 2):
                x = i * r * 1.6 + (row % 2) * r * 0.8
                for k in range(3):
                    rr = r - k * r // 3
                    g.ellipse([x - rr, y - rr, x + rr, y + rr], outline=c2 + (150 - row * 25,), width=max(1, m // 120))
        bw = max(2, m // 40)
        g.rectangle([bw, bw, w - bw, h - bw], outline=c2 + (230,), width=max(1, m // 120))
        g.rectangle([bw * 2, bw * 2, w - bw * 2, h - bw * 2], outline=c2 + (140,), width=max(1, m // 220))
    return img


def render(kind: str, name: str, face_mm, brief: dict, px_long: int | None = None, dpi: float | None = None,
           seed: int = 0) -> Image.Image:
    """Draw the design for one printed item. Size: px_long pixels on the long side, or `dpi` at 1:1."""
    fw, fh = face_mm
    if dpi:
        w, h = max(8, round(fw / 25.4 * dpi)), max(8, round(fh / 25.4 * dpi))
    else:
        L = px_long or 1600
        s = L / max(fw, fh)
        w, h = max(8, round(fw * s)), max(8, round(fh * s))
    c1, c2 = _rgb((brief.get("colors") or ["#1d4ed8", "#22d3ee"])[0]), _rgb((brief.get("colors") or ["#1d4ed8", "#22d3ee"])[1])
    style = brief.get("style") or "科技"
    T = texts_for(kind, name, brief)
    img = background(w, h, c1, c2, style, seed=hash((kind, name)) % 1000 + seed)
    g = ImageDraw.Draw(img, "RGBA")
    m = min(w, h)
    ink = (255, 255, 255) if _lum(c1) < 170 else (20, 20, 20)
    acc = c2 if abs(_lum(c2) - _lum(c1)) > 40 else ink
    horizontal = w >= h * 1.25
    if T.get("badge"):
        g.rectangle([0, 0, w, int(h * 0.18)], fill=(255, 255, 255, 235))
        g.ellipse([w / 2 - w * 0.06, h * 0.05, w / 2 + w * 0.06, h * 0.13], fill=(200, 200, 200))  # punch hole
        f = fit(g, T["kicker"], w * 0.8, int(h * 0.12), True)
        g.text((w / 2, h * 0.36), T["kicker"], font=f, fill=ink, anchor="mm")
        f = fit(g, T["title"], w * 0.86, int(h * 0.07), True)
        g.text((w / 2, h * 0.52), T["title"], font=f, fill=acc, anchor="mm")
        g.rectangle([w * 0.1, h * 0.66, w * 0.9, h * 0.8], fill=(255, 255, 255, 230))
        f = fit(g, T["foot"], w * 0.75, int(h * 0.06))
        g.text((w / 2, h * 0.73), T["foot"], font=f, fill=(40, 40, 40), anchor="mm")
        g.text((w / 2, h * 0.9), T["sub"], font=fit(g, T["sub"] or " ", w * 0.86, int(h * 0.045)), fill=ink, anchor="mm")
        return img
    if T.get("arrow"):
        f = fit(g, T["kicker"], w * 0.86, int(w * 0.28), True)
        g.text((w / 2, h * 0.2), T["kicker"], font=f, fill=ink, anchor="mm")
        ax, ay, s = w / 2, h * 0.5, w * 0.32
        g.polygon([(ax - s, ay - s * 0.25), (ax + s * 0.1, ay - s * 0.25), (ax + s * 0.1, ay - s * 0.6), (ax + s, ay),
                   (ax + s * 0.1, ay + s * 0.6), (ax + s * 0.1, ay + s * 0.25), (ax - s, ay + s * 0.25)], fill=acc + (255,))
        _wrap_center(g, T["title"], w * 0.86, h * 0.7, font(int(w * 0.09), True), ink, max_h=h * 0.18)
        if T["sub"]:
            g.text((w / 2, h * 0.93), T["sub"], font=fit(g, T["sub"], w * 0.86, int(w * 0.06)), fill=ink, anchor="mm")
        return img
    if horizontal:
        if T["kicker"]:
            f = fit(g, T["kicker"], w * 0.5, int(h * 0.075))
            g.text((w / 2, h * 0.2), T["kicker"], font=f, fill=acc, anchor="mm")
        f = fit(g, T["title"], w * 0.82, int(h * 0.24), True)
        g.text((w / 2 + m * 0.006, h * 0.43 + m * 0.006), T["title"], font=f, fill=(0, 0, 0, 90), anchor="mm")
        g.text((w / 2, h * 0.43), T["title"], font=f, fill=ink, anchor="mm")
        g.rectangle([w * 0.38, h * 0.56, w * 0.62, h * 0.56 + max(2, m * 0.012)], fill=acc + (255,))
        if T["sub"]:
            f = fit(g, T["sub"], w * 0.7, int(h * 0.08))
            g.text((w / 2, h * 0.67), T["sub"], font=f, fill=ink, anchor="mm")
        if T["foot"]:
            f = fit(g, T["foot"], w * 0.5, int(h * 0.05))
            g.text((w / 2, h * 0.86), T["foot"], font=f, fill=ink + (200,), anchor="mm")
        return img
    # vertical / square
    if T["kicker"]:
        f = fit(g, T["kicker"], w * 0.8, int(w * 0.13), True)
        g.text((w / 2, h * 0.1), T["kicker"], font=f, fill=acc, anchor="mm")
    square = h < w * 1.3
    y = _wrap_center(g, T["title"], w * 0.84, h * (0.2 if square else 0.2), font(int(w * 0.16), True), ink,
                     max_h=h * (0.3 if square else 0.24))
    r = min(w * 0.3, (h * 0.78 - y) * 0.42)
    cx, cy = w / 2, y + r + h * 0.03
    if T.get("qr"):
        q = w * 0.22
        g.rectangle([cx - q, cy - q, cx + q, cy + q], fill=(255, 255, 255, 245))
        g.text((cx, cy), "二维码位", font=fit(g, "二维码位", q * 1.6, int(q * 0.35)), fill=(90, 90, 90), anchor="mm")
    else:
        for k in range(4):
            rr = r * (1 - k * 0.22)
            g.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=acc + (220 - k * 40,), width=max(2, int(w * 0.012)))
        f2 = fit(g, T["tag"] or "活动", r * 1.2, int(r * 0.42), True)
        g.text((cx, cy), T["tag"] or "活动", font=f2, fill=ink, anchor="mm")
    if T["sub"]:
        f = fit(g, T["sub"], w * 0.84, int(w * 0.07))
        g.text((w / 2, h * 0.82), T["sub"], font=f, fill=ink, anchor="mm")
    if T["foot"]:
        f = fit(g, T["foot"], w * 0.84, int(w * 0.06))
        g.text((w / 2, h * 0.92), T["foot"], font=f, fill=ink + (220,), anchor="mm")
    return img


def _tokens(text):
    out, cur = [], ""
    for ch in text:
        if ch.isascii() and ch != " ":
            cur += ch
        else:
            if cur:
                out.append(cur)
                cur = ""
            out.append(ch)
    if cur:
        out.append(cur)
    return out


def _lines(g, text, max_w, f):
    lines, cur = [], ""
    for tk in _tokens(text):
        if g.textlength((cur + tk).strip(), font=f) > max_w and cur.strip():
            lines.append(cur.strip())
            cur = tk
        else:
            cur += tk
    if cur.strip():
        lines.append(cur.strip())
    return lines


def fit_block(g, text, max_w, max_h, start, bold=True, max_lines=3):
    """Largest font whose word-wrapped text fits in max_w x max_h within max_lines."""
    s = int(start)
    while s > 8:
        f = font(s, bold)
        ls = _lines(g, text, max_w, f)
        if len(ls) <= max_lines and len(ls) * s * 1.2 <= max_h and all(g.textlength(x, font=f) <= max_w for x in ls):
            return f, ls
        s = int(s * 0.93)
    f = font(8, bold)
    return f, _lines(g, text, max_w, f)


def _wrap_center(g, text, max_w, y, f, fill, max_h=None) -> float:
    """Draw text centred and word-wrapped from y; returns the y below the last line."""
    if max_h:
        f, lines = fit_block(g, text, max_w, max_h, f.size)
    else:
        lines = _lines(g, text, max_w, f)
    lh = f.size * 1.2
    for ln in lines[:4]:
        g.text((g.im.size[0] / 2, y), ln, font=f, fill=fill, anchor="mt")
        y += lh
    return y


def print_items(project: dict) -> list[dict]:
    """Every printed material of a project with its art spec — the size table #29 starts from."""
    from . import catalog

    pk = catalog.by_kind()
    out = []
    for g in project.get("bom", []):
        it = pk.get(g["kind"])
        if not it or not it.get("print") or not g.get("size"):
            continue
        pt = next((p for p in project.get("points", []) if p.get("code") in g.get("points", [])), None)
        out.append({"item_no": g["item_no"], "kind": g["kind"], "name": g["name"] if not pt else pt["name"].split("（")[0],
                    "point_name": pt["name"] if pt else g["name"], "w": g["size"][0], "h": g["size"][1],
                    "bleed": it.get("bleed_mm", 3), "material": it["material"], "process": it["print"],
                    "qty": g["qty"], "points": g.get("points", []),
                    "double": g["kind"] in ("flag", "tablecard")})
    return out
