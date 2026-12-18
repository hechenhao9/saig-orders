"""Three procedural pattern sets for a typed theme (fully offline, vector):

  A 砖拱连续纹样  — half-drop repeat of stylised arch windows / theme motif over a brick-bond ground + enamel name plate
  B 复古套色海报  — 3-colour risograph-style poster: halftone dots, sun disc, stylised symmetric facade, misregistered key line
  C 装饰艺术徽章  — art-deco roundel: ring lettering, sunburst, fan-scale ground, deco corners

Building shapes are generic, symmetric and clearly stylised (标注“风格化纹样，非建筑测绘”); only features recorded in
the knowledge base are hinted (e.g. 巴公房子 red brick / four storeys / symmetric; 詹天佑故居 two storeys).
"""
from __future__ import annotations

import math

from .vec import Art, arc_pts, arch_pts, fit_size, mix, rrect_pts, star_pts, text_width

SETS = [
    {"key": "A", "name": "砖拱连续纹样", "desc": "半错位四方连续：拱窗 + 主题纹样 + 砖砌底纹，中央珐琅街牌式名牌"},
    {"key": "B", "name": "复古套色海报", "desc": "三套色孔版（Riso）风格：网点渐变、日轮、对称立面剪影、错版描线"},
    {"key": "C", "name": "装饰艺术徽章", "desc": "Art Deco 圆徽：环形字、放射光芒、扇鳞底纹、几何角花"},
]

FLOORS = {"bagong": 4, "zhan": 2}  # documented storeys (bagong.style 四层; zhan.style 二层); others generic 3


class Ctx:
    def __init__(self, tw, th, b):
        self.tw, self.th, self.b = tw, th, b
        self.W, self.H = tw + 2 * b, th + 2 * b
        self.tx, self.ty = b, b
        self.s = min(tw, th)
        self.land = tw >= th
        self.safe = b + max(3.0, 0.06 * self.s)  # keep text this far from the bleed edge
        self.small = self.s < 70


# ---------------------------------------------------------------- text helpers
def wrap(s: str, size: float, max_w: float) -> list[str]:
    lines, cur = [], ""
    for ch in s:
        if text_width(cur + ch, size) > max_w and cur:
            if ch in "，。、；：）》”":
                cur, ch = cur[:-1], cur[-1] + ch
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def text_block(art, x, y, s, size, color, max_w, lead=1.45, anchor="l"):
    lines = wrap(s, size, max_w)
    for i, ln in enumerate(lines):
        art.text(x, y + i * size * lead, ln, size, color, anchor=anchor)
    return y + len(lines) * size * lead


def ring_text(art, cx, cy, r, unit, size, color, start=-90):
    """Repeat `unit` round the ring so the glyphs are evenly tracked (no huge gaps)."""
    circ = 2 * math.pi * r
    uw = text_width(unit, size)
    n = max(1, int(circ / (uw * 1.08)))
    s = unit * n
    widths = [text_width(ch, size) for ch in s]
    gap = max(0.0, (circ - sum(widths)) / len(s))
    a = start
    for ch, w in zip(s, widths):
        step = (w + gap) / circ * 360
        mid = a + step / 2
        x, y = cx + r * math.cos(math.radians(mid)), cy + r * math.sin(math.radians(mid))
        ox, oy = size * 0.35 * math.cos(math.radians(mid)), size * 0.35 * math.sin(math.radians(mid))
        if ch.strip():
            art.text(x + ox, y + oy, ch, size, color, anchor="c", rot=mid + 90)
        a += step


# ---------------------------------------------------------------- motif drawers (all sized by w)
def arch_window(art, x, y, w, h, frame, glass, light):
    art.poly(arch_pts(x, y, w, h), fill=frame)
    i = w * 0.15
    art.poly(arch_pts(x + i, y + i, w - 2 * i, h - 1.6 * i), fill=glass)
    sw = max(0.18, w * 0.05)
    cx = x + w / 2
    art.line([(cx, y + i), (cx, y + h - 0.6 * i)], light, sw)
    yy = y + w / 2 + (h - w / 2) * 0.35
    art.line([(x + i, yy), (x + w - i, yy)], light, sw)
    art.poly([(cx - w * 0.09, y - w * 0.02), (cx + w * 0.09, y - w * 0.02), (cx + w * 0.06, y + i * 1.1), (cx - w * 0.06, y + i * 1.1)], fill=light)
    art.rect(x - w * 0.08, y + h - 0.6 * i, w * 1.16, w * 0.1, fill=frame)


def tea_leaf(art, cx, cy, L, rot, fill, vein):
    """Lens-shaped leaf of length L pointing at angle rot (deg)."""
    r = L * 0.62
    d = math.sqrt(max(r * r - (L / 2) ** 2, 0))
    a = math.degrees(math.asin(min(1, (L / 2) / r)))
    local = arc_pts(0, d, r, -90 - a, -90 + a, 14) + arc_pts(0, -d, r, 90 - a, 90 + a, 14)
    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    # local leaf axis is x; rotate
    pts = [(cx + px * ca - py * sa, cy + px * sa + py * ca) for px, py in local]
    art.poly(pts, fill=fill)
    art.line([(cx - L * 0.42 * ca, cy - L * 0.42 * sa), (cx + L * 0.42 * ca, cy + L * 0.42 * sa)], vein, max(0.15, L * 0.04))


def tea_sprig(art, cx, cy, w, leaf, vein, stem):
    art.line([(cx, cy + w * 0.5), (cx, cy - w * 0.35)], stem, max(0.2, w * 0.045))
    tea_leaf(art, cx - w * 0.2, cy + w * 0.05, w * 0.5, -140, leaf, vein)
    tea_leaf(art, cx + w * 0.2, cy - w * 0.1, w * 0.5, -40, leaf, vein)
    tea_leaf(art, cx, cy - w * 0.38, w * 0.38, -90, leaf, vein)


def onion_dome(art, cx, base_y, w, fill, line):
    h = w * 1.25
    prof = []
    for i in range(41):
        t = i / 40  # 0 = base, 1 = tip
        rr = w / 2 * (0.55 + 0.45 * math.sin(math.pi * t / 0.8)) if t < 0.4 else w / 2 * ((1 - t) / 0.6) ** 1.5
        prof.append((rr, base_y - t * h))
    art.poly([(cx + rx, y) for rx, y in prof] + [(cx - rx, y) for rx, y in reversed(prof)], fill=fill)
    art.line([(cx, base_y - h), (cx, base_y - h - w * 0.35)], line, max(0.2, w * 0.06))
    art.rect(cx - w * 0.42, base_y, w * 0.84, w * 0.18, fill=line)


def factory_gate(art, x, y, w, h, frame, door, light):
    art.poly(arch_pts(x, y, w, h), fill=frame)
    i = w * 0.1
    art.poly(arch_pts(x + i, y + i, w - 2 * i, h - i), fill=door)
    sw = max(0.2, w * 0.03)
    for k in range(1, 4):
        xx = x + i + (w - 2 * i) * k / 4
        art.line([(xx, y + w * 0.5), (xx, y + h)], light, sw)
    art.line([(x + w / 2, y + i), (x + w / 2, y + h)], light, sw * 1.6)


def chute(art, x0, y0, x1, y1, wd, fill, rail):
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    nx, ny = -dy / L * wd, dx / L * wd
    art.poly([(x0, y0), (x1, y1), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny)], fill=fill)
    art.line([(x0, y0), (x1, y1)], rail, max(0.2, wd * 0.18))


def rails(art, x, y, w, h, color, tie):
    """Front-on perspective track from bottom edge (y+h) to a vanishing band at y."""
    cx = x + w / 2
    for k in range(9):
        t = k / 8
        yy = y + h * (t ** 1.7)
        half = w * (0.08 + 0.42 * t ** 1.7)
        art.rect(cx - half * 1.25, yy - h * 0.012 * (0.4 + t), half * 2.5, h * 0.024 * (0.4 + t), fill=tie)
    for sgn in (-1, 1):
        art.poly([(cx + sgn * w * 0.08, y), (cx + sgn * w * 0.085, y), (cx + sgn * w * 0.52, y + h), (cx + sgn * w * 0.46, y + h)], fill=color)


def brick_ground(art, x, y, w, h, course, color):
    subs = []
    bl = course * 2.6
    r, yy = 0, y
    mort = max(0.12, course * 0.09)
    while yy < y + h:
        subs.append([(x, yy), (x + w, yy), (x + w, yy + mort), (x, yy + mort)])
        off = (bl / 2) if r % 2 else 0
        xx = x - off
        while xx < x + w:
            if xx > x:
                subs.append([(xx, yy), (xx + mort, yy), (xx + mort, yy + course), (xx, yy + course)])
            xx += bl
        yy += course
        r += 1
    art.path(subs, fill=color, evenodd=False)


def theme_icon(art, th, kind, cx, cy, w, pal, on_dark=False):
    """A single emblem motif centred at (cx, cy), about w wide."""
    light = pal["paper"]
    if kind == "dome":
        onion_dome(art, cx, cy + w * 0.55, w * 0.62, pal["c2"], light if on_dark else pal["ink"])
    elif kind == "tea":
        tea_sprig(art, cx, cy, w * 0.9, pal["c2"] if on_dark else pal["c3"], light if on_dark else pal["paper"], pal["c2"] if on_dark else pal["ink"])
    elif kind == "gate":
        factory_gate(art, cx - w * 0.34, cy - w * 0.45, w * 0.68, w * 0.9, pal["c2"], pal["c3"] if not on_dark else pal["c1"], light)
    elif kind == "rail":
        rails(art, cx - w * 0.5, cy - w * 0.4, w, w * 0.8, pal["c2"], light if on_dark else pal["c1"])
    elif kind == "date" and th.get("year_label"):
        sz = fit_size(th["year_label"], w * 1.05, w * 0.5)
        art.text(cx, cy + sz * 0.35, th["year_label"], sz, pal["c2"], anchor="c", bold=True)
    else:
        arch_window(art, cx - w * 0.3, cy - w * 0.45, w * 0.6, w * 0.9, pal["c2"], pal["c3"] if not on_dark else pal["c1"], light)


def alt_motif(th):
    for m in th["motifs"]:
        if m not in ("arch", "brick"):
            return m
    return "star"


def footer(art, c: Ctx, color, th, set_name, centred=False):
    if c.small:
        return
    size = max(2.0, c.s * 0.022)
    y = c.ty + c.th - (c.safe - c.b) * 0.7
    if centred:
        art.text(c.W / 2, y, f"墨以文化 · {set_name} · 风格化纹样，非建筑测绘", size * 0.85, color, anchor="c")
        return
    art.text(c.safe, y, f"墨以文化 · 江岸老街文创 · {set_name}", size, color)
    art.text(c.W - c.safe, y, "风格化纹样，非建筑测绘", size, color, anchor="r")


# ================================================================= Set A
def design_a(th, c: Ctx) -> Art:
    pal = th["palette"]
    art = Art(c.W, c.H)
    art.rect(0, 0, c.W, c.H, fill=pal["paper"])
    T = c.s / (3 if c.small else (4 if c.s < 150 else 5.2))
    brick_ground(art, 0, 0, c.W, c.H, T / 6, mix(pal["paper"], pal["c1"], 0.13))

    tile = Art(T, T)
    arch_window(tile, T * 0.28, T * 0.14, T * 0.44, T * 0.7, pal["c1"], pal["c3"], pal["paper"])
    art.define("arch", tile)
    alt = Art(T, T)
    kind = alt_motif(th)
    if kind == "tea":
        tea_sprig(alt, T / 2, T / 2, T * 0.5, pal["c3"], pal["paper"], pal["ink"])
    elif kind == "dome":
        onion_dome(alt, T / 2, T * 0.72, T * 0.34, pal["c3"], pal["ink"])
    elif kind == "gate":
        factory_gate(alt, T * 0.3, T * 0.2, T * 0.4, T * 0.6, pal["c3"], pal["c1"], pal["paper"])
    elif kind == "rail":
        rails(alt, T * 0.22, T * 0.24, T * 0.56, T * 0.52, pal["c3"], pal["c1"])
    else:
        alt.poly(star_pts(T / 2, T / 2, T * 0.2, T * 0.07, 4), fill=pal["c3"])
        alt.circle(T / 2, T / 2, T * 0.045, fill=pal["c2"])
    art.define("alt", alt)
    dot = Art(T * 0.3, T * 0.3)
    dot.poly(star_pts(T * 0.15, T * 0.15, T * 0.12, T * 0.035, 4, rot=-90), fill=pal["c2"])
    art.define("dot", dot)

    cols = int(c.W / T) + 2
    rows = int(c.H / T) + 2
    x0 = (c.W - (cols - 1) * T) / 2
    y0 = (c.H - (rows - 1) * T) / 2
    for i in range(cols):
        for j in range(-1, rows):
            x = x0 + i * T
            y = y0 + j * T + (T / 2 if i % 2 else 0)
            art.use("arch" if (i + j) % 2 == 0 else "alt", x, y)
            art.use("dot", x + T / 2, y + T / 2)

    # enamel name plate
    name = th["badge"]
    pw = c.tw * (0.62 if c.land else 0.7)
    ns = fit_size(name, pw * 0.78, (c.s * (0.15 if c.small else 0.11)), spacing=0)
    sub = th["en"]
    ss = fit_size(sub, pw * 0.74, max(1.6, ns * 0.24), spacing=ns * 0.06)
    ph = ns * 1.25 + ss * 2.6 + (ns * 0.45 if th.get("year_label") and not c.small else 0)
    px = (c.W - pw) / 2
    py = c.ty + c.th * (0.5 if c.land else 0.56) - ph / 2
    pad = T * 0.3
    art.rrect(px - pad, py - pad, pw + 2 * pad, ph + 2 * pad, (ph + 2 * pad) * 0.12, fill=pal["paper"])
    art.rrect(px, py, pw, ph, ph * 0.12, fill=pal["c3"])
    ins = ph * 0.07
    art.poly(rrect_pts(px + ins, py + ins, pw - 2 * ins, ph - 2 * ins, ph * 0.08), stroke=pal["paper"], sw=max(0.25, ph * 0.012))
    yy = py + ins + ns * 1.08
    art.text(c.W / 2, yy, name, ns, pal["paper"], anchor="c", bold=True)
    yy += ss * 1.9
    art.text(c.W / 2, yy, sub, ss, pal["c2"], anchor="c", spacing=ns * 0.06)
    if th.get("year_label") and not c.small:
        ys = ss * 1.15
        art.text(c.W / 2, yy + ys * 1.9, f"— {th['year_label']} —", ys, pal["paper"], anchor="c", spacing=ys * 0.3)
    for sx in (px + ins * 2.2, px + pw - ins * 2.2):
        art.circle(sx, py + ph / 2, max(0.5, ph * 0.035), fill=pal["c2"])

    if not c.small:
        band = max(4.0, c.s * 0.065)
        art.rect(0, c.ty + c.th - (c.safe - c.b) - band * 0.85, c.W, c.H, fill=pal["paper"])
        art.line([(0, c.ty + c.th - (c.safe - c.b) - band * 0.85), (c.W, c.ty + c.th - (c.safe - c.b) - band * 0.85)], pal["c1"], 0.35)
        footer(art, c, pal["ink"], th, "砖拱连续纹样")
    return art


# ================================================================= Set B
def facade(art, th, x, y, w, h, pal, k=1.0):
    """Generic symmetric stylised facade (no specific building is measured or copied)."""
    floors = FLOORS.get(th["id"], 3)
    ink, c1, c3, paper = pal["ink"], pal["c1"], pal["c3"], pal["paper"]
    bays = 7 if w / h > 1.1 else 5
    art.rect(x, y, w, h, fill=c1)
    corn = h * 0.035
    art.rect(x - w * 0.02, y - corn, w * 1.04, corn * 1.6, fill=ink)
    # parapet with a modest central raise (generic)
    art.rect(x + w * 0.35, y - corn * 3.2, w * 0.30, corn * 2.4, fill=c1)
    art.rect(x + w * 0.33, y - corn * 3.8, w * 0.34, corn * 0.9, fill=ink)
    fh = (h - corn) / floors
    bw = w / bays
    for f in range(floors):
        fy = y + corn + f * fh
        ground = f == floors - 1
        if f:
            art.rect(x, fy - fh * 0.04, w, fh * 0.06, fill=mix(c1, ink, 0.35))
        for bi in range(bays):
            bx = x + bi * bw
            if ground and th["id"] == "pinghe" and bi == bays // 2:
                factory_gate(art, bx - bw * 0.2, fy + fh * 0.08, bw * 1.4, fh * 0.92, ink, c3, paper)
                continue
            if ground:
                art.poly(arch_pts(bx + bw * 0.16, fy + fh * 0.18, bw * 0.68, fh * 0.82), fill=paper)
                art.poly(arch_pts(bx + bw * 0.26, fy + fh * 0.28, bw * 0.48, fh * 0.72), fill=c3)
            else:
                ww = bw * 0.46
                art.poly(arch_pts(bx + (bw - ww) / 2, fy + fh * 0.2, ww, fh * 0.62), fill=paper)
                art.poly(arch_pts(bx + (bw - ww) / 2 + ww * 0.16, fy + fh * 0.2 + ww * 0.16, ww * 0.68, fh * 0.62 - ww * 0.22), fill=c3)
    # misregistered key line (riso feel)
    off = max(0.35, w * 0.006)
    art.poly([(x + off, y - corn + off), (x + w + off, y - corn + off), (x + w + off, y + h + off), (x + off, y + h + off)], stroke=ink, sw=max(0.25, w * 0.004))


def street_row(art, th, x, base, w, h, pal):
    """A generic, clearly invented old-street skyline (varied low blocks with arch windows).

    Used when the knowledge base does not document a building's form, so no specific facade is implied.
    The centre carries only the documented feature as an emblem (东正教堂 洋葱头穹顶 / 平和打包厂 厂门与滑梯)."""
    ink, c1, c3, paper = pal["ink"], pal["c1"], pal["c3"], pal["paper"]
    blocks = [(0.17, 0.62, 2), (0.15, 0.84, 3), (0.20, 0.0, 0), (0.16, 0.74, 3), (0.18, 0.56, 2)]
    tot = sum(b[0] for b in blocks)
    xx = x
    shades = [c1, mix(c1, ink, 0.25), None, mix(c1, paper, 0.18), mix(c1, ink, 0.12)]
    for (bw_, bh_, fl), col in zip(blocks, shades):
        bw = w * bw_ / tot
        if fl == 0:  # centre slot: emblem of the documented feature, or a free-standing arch
            ex = xx + bw / 2
            kind = alt_motif(th)
            if kind == "dome":
                onion_dome(art, ex, base - h * 0.42, bw * 0.55, c3, ink)
                art.rect(ex - bw * 0.3, base - h * 0.42 + bw * 0.1, bw * 0.6, h * 0.42 - bw * 0.1, fill=c1)
                art.poly(arch_pts(ex - bw * 0.12, base - h * 0.32, bw * 0.24, h * 0.32), fill=c3)
            elif kind == "gate":
                factory_gate(art, xx + bw * 0.08, base - h * 0.78, bw * 0.84, h * 0.78, ink, c3, paper)
                chute(art, xx + bw * 0.95, base - h * 1.0, xx + bw * 1.25, base - h * 0.5, bw * 0.06, ink, pal["c2"])
            else:
                art.poly(arch_pts(xx + bw * 0.1, base - h * 0.9, bw * 0.8, h * 0.9), fill=ink)
                art.poly(arch_pts(xx + bw * 0.2, base - h * 0.8, bw * 0.6, h * 0.8), fill=c3)
            xx += bw
            continue
        bh = h * bh_
        top = base - bh
        art.rect(xx, top, bw, bh, fill=col)
        art.rect(xx - bw * 0.03, top - h * 0.03, bw * 1.06, h * 0.045, fill=ink)
        fh = bh / fl
        bays = 2 if bw < w * 0.17 else 3
        for f in range(fl):
            for bi in range(bays):
                cw = bw / bays
                ww = cw * 0.44
                wx = xx + bi * cw + (cw - ww) / 2
                wy = top + f * fh + fh * 0.22
                art.poly(arch_pts(wx, wy, ww, fh * 0.6), fill=paper)
                art.poly(arch_pts(wx + ww * 0.18, wy + ww * 0.18, ww * 0.64, fh * 0.6 - ww * 0.24), fill=c3)
        xx += bw


def design_b(th, c: Ctx) -> Art:
    pal = th["palette"]
    art = Art(c.W, c.H)
    art.rect(0, 0, c.W, c.H, fill=pal["paper"])
    if c.land and not c.small:
        ix, iy, iw, ih = c.W * 0.40, 0, c.W * 0.60, c.H
        tx, tw_ = c.safe + c.tw * 0.01, c.W * 0.40 - c.safe - c.tw * 0.03
    elif c.small:
        ix, iy, iw, ih = 0, 0, c.W, c.H
        tx, tw_ = c.safe, c.tw * 0.5
    else:
        ix, iy, iw, ih = 0, 0, c.W, c.H * 0.64
        tx, tw_ = c.safe + c.tw * 0.02, c.tw * 0.9
    # illustration panel (full-bleed on its side)
    art.clip([(ix, iy), (ix + iw, iy), (ix + iw, iy + ih), (ix, iy + ih)])
    art.rect(ix, iy, iw, ih, fill=mix(pal["paper"], pal["c2"], 0.28))
    R = min(iw, ih) * 0.30
    scx, scy = ix + iw * 0.70, iy + ih * 0.30
    art.circle(scx, scy, R, fill=pal["c2"])
    # halftone ground
    p = max(1.4, iw / 34)
    dot_subs = []
    rows = int(ih / p) + 1
    for r in range(rows):
        yy = iy + r * p + p / 2
        t = (yy - iy) / ih
        if t < 0.35:
            continue
        rad = p * 0.48 * min(1, (t - 0.35) / 0.55) ** 1.2
        if rad < 0.08:
            continue
        for q in range(int(iw / p) + 2):
            xx = ix + q * p + (p / 2 if r % 2 else 0)
            dot_subs.append(arc_pts(xx, yy, rad, 0, 360, 10))
    art.path(dot_subs, fill=mix(pal["c3"], pal["paper"], 0.25), evenodd=False)
    # facade
    fw = iw * (0.74 if c.land else 0.72)
    fh = ih * (0.46 if c.land else 0.44)
    fx = ix + (iw - fw) / 2
    fy = iy + ih * 0.88 - fh
    if th["id"] in FLOORS:
        facade(art, th, fx, fy, fw, fh, pal)  # storeys / brick / symmetry documented in the KB
    else:
        street_row(art, th, ix + iw * 0.04, iy + ih * 0.88, iw * 0.92, fh, pal)
    art.rect(ix, iy + ih * 0.88, iw, ih * 0.12 + 1, fill=pal["ink"])
    if "rail" in th["motifs"]:
        rails(art, ix + iw * 0.25, iy + ih * 0.885, iw * 0.5, ih * 0.12, pal["c2"], mix(pal["ink"], pal["paper"], 0.25))
    if "tea" in th["motifs"]:
        tea_sprig(art, ix + iw * 0.14, iy + ih * 0.2, min(iw, ih) * 0.16, pal["c3"], pal["paper"], pal["ink"])
    art.unclip()

    # typography
    name = th["badge"]
    if c.small:
        ns = fit_size(name, c.tw * 0.8, c.s * 0.16)
        art.rect(0, 0, c.W, c.safe + ns * 1.3, fill=pal["paper"])
        art.text(c.W / 2, c.safe + ns * 0.9, name, ns, pal["ink"], anchor="c", bold=True)
        if th.get("year_label"):
            art.text(c.W / 2, iy + ih * 0.955, th["year_label"], ns * 0.45, pal["c2"], anchor="c", spacing=ns * 0.08)
        return art
    if c.land:
        y = c.safe + c.s * 0.04
        ks = max(2.1, c.s * 0.03)
        art.text(tx, y + ks, th["kicker"], ks, pal["c1"], spacing=ks * 0.15)
        # big vertical-ish stacked title: two lines max
        ns = min(c.s * 0.16, tw_ / max(1, min(len(name), 4)) * 0.98)
        lines = [name[i:i + 4] for i in range(0, len(name), 4)][:2]
        y += ks + ns * 1.15
        for ln in lines:
            art.text(tx, y, ln, ns, pal["ink"], bold=True)
            y += ns * 1.12
        es = fit_size(th["en"], tw_, ks * 0.95, spacing=ks * 0.12)
        art.text(tx, y - ns * 0.3, th["en"], es, pal["c3"], spacing=ks * 0.12)
        y += ks * 1.2
        if th.get("year_label"):
            ys = c.s * 0.11
            art.text(tx, y + ys * 0.95, th["year_label"], ys, pal["c1"], spacing=ys * 0.05)
            y += ys * 1.25
        art.line([(tx, y), (tx + tw_ * 0.3, y)], pal["ink"], 0.4)
        y += ks * 1.6
        if th["facts"]:
            fs = max(2.1, c.s * 0.026)
            y = text_block(art, tx, y, th["facts"][0]["zh"], fs, pal["ink"], tw_)
            srcs = "、".join(sorted({s["publisher"].split("（")[0].split(" / ")[0] for s in th["facts"][0]["sources"]}))
            text_block(art, tx, y + fs * 0.3, f"出处：{srcs}", fs * 0.82, mix(pal["ink"], pal["paper"], 0.35), tw_)
    else:
        # stack from the illustration's bottom edge to just above the footer, evenly spread
        top, bottom = ih, c.ty + c.th - (c.safe - c.b) * 0.7 - max(2.0, c.s * 0.022) * 1.8
        ks = max(2.4, c.s * 0.022)
        ns = fit_size(name, c.tw * 0.86, c.s * 0.13)
        fs = max(2.4, c.s * 0.017)
        flines = wrap(th["facts"][0]["zh"], fs, c.tw * 0.72) if th["facts"] else []
        rows = [("k", ks * 1.2), ("n", ns), ("e", ks * 1.25)] + [("f", fs)] * len(flines)
        total = sum(h for _, h in rows) + ks * 1.2 * 2 + ns * 0.25 + fs * 0.5 * max(0, len(flines) - 1)
        y = top + (bottom - top - total) / 2
        y += ks * 1.2
        art.text(c.W / 2, y, th["kicker"], ks * 1.2, pal["c1"], anchor="c", spacing=ks * 0.4)
        y += ks * 1.2 + ns
        art.text(c.W / 2, y, name, ns, pal["ink"], anchor="c", bold=True, spacing=ns * 0.05)
        y += ns * 0.25 + ks * 1.25 + ks * 0.6
        art.text(c.W / 2, y, th["en"] + (f" · {th['year_label']}" if th.get("year_label") else ""), ks * 1.25, pal["c3"], anchor="c", spacing=ks * 0.3)
        y += ks * 0.6
        for ln in flines:
            y += fs * 1.5
            art.text(c.W / 2, y, ln, fs, mix(pal["ink"], pal["paper"], 0.15), anchor="c")
    footer(art, c, mix(pal["ink"], pal["paper"], 0.25), th, "复古套色海报")
    return art


# ================================================================= Set C
def fan_ground(art, c: Ctx, color, base, unit):
    sc = Art(unit * 2, unit)
    for k, rr in enumerate((1.0, 0.78, 0.56, 0.34)):
        sc.poly(arc_pts(unit, unit, unit * rr, 180, 360, 28) + [(unit, unit)], fill=color if k % 2 == 0 else base)
    art.define("fan", sc)
    rows = int(c.H / (unit * 0.5)) + 3
    cols = int(c.W / (unit * 2)) + 3
    for r in range(rows):
        for q in range(-1, cols):
            x = q * unit * 2 + (unit if r % 2 else 0)
            art.use("fan", x, r * unit * 0.5)


def deco_corners(art, c: Ctx, color):
    m = c.safe
    L = c.s * 0.12
    sw = max(0.3, c.s * 0.006)
    for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
        x = m if sx > 0 else c.W - m
        y = m if sy > 0 else c.H - m
        art.line([(x, y + sy * L), (x, y), (x + sx * L, y)], color, sw, cap=2)
        d = L * 0.22
        art.line([(x + sx * d, y + sy * L * 0.6), (x + sx * d, y + sy * d), (x + sx * L * 0.6, y + sy * d)], color, sw * 0.7, cap=2)
        art.poly(star_pts(x + sx * d * 2.2, y + sy * d * 2.2, d * 0.5, d * 0.16, 4), fill=color)


def badge(art, th, cx, cy, R, pal):
    art.circle(cx, cy, R * 1.04, fill=pal["c3"])
    art.circle(cx, cy, R, fill=pal["c2"])
    art.circle(cx, cy, R * 0.955, fill=pal["paper"])
    art.circle(cx, cy, R * 0.93, stroke=pal["c3"], sw=max(0.2, R * 0.006))
    rs = R * 0.08
    ring = f"{th['badge']} ✦ {th['en']} ✦ " if len(th["en"]) <= 24 else f"{th['badge']} ✦ 江岸老街 ✦ "
    ring = ring.replace("✦", "·")
    ring_text(art, cx, cy, R * 0.835, ring, rs, pal["c3"])
    art.circle(cx, cy, R * 0.73, stroke=pal["c3"], sw=max(0.2, R * 0.006))
    rin = R * 0.70
    art.circle(cx, cy, rin, fill=pal["c1"])
    art.clip(arc_pts(cx, cy, rin, 0, 360, 72))
    rays = []
    n = 36
    for i in range(n):
        if i % 2:
            continue
        a0, a1 = 360 * i / n, 360 * (i + 1) / n
        rays.append([(cx, cy)] + arc_pts(cx, cy, rin * 1.1, a0, a1, 3))
    art.path(rays, fill=mix(pal["c1"], pal["c2"], 0.22), evenodd=False)
    art.unclip()
    art.circle(cx, cy, rin * 0.52, fill=pal["c1"])
    kind = alt_motif(th)
    if kind == "star":
        kind = "arch"
    theme_icon(art, th, kind, cx, cy - rin * 0.30, rin * 0.62, pal, on_dark=True)
    name = th["badge"]
    ns = fit_size(name, rin * 1.45, rin * 0.27)
    art.rrect(cx - rin * 0.88, cy + rin * 0.16, rin * 1.76, ns * 1.45, ns * 0.2, fill=pal["c3"])
    art.text(cx, cy + rin * 0.16 + ns * 1.08, name, ns, pal["paper"], anchor="c", bold=True)
    if th.get("year_label") and kind != "date":
        ys = rin * 0.15
        art.text(cx, cy + rin * 0.16 + ns * 1.45 + ys * 1.45, th["year_label"], ys, pal["c2"], anchor="c", spacing=ys * 0.3)
    else:
        art.poly(star_pts(cx, cy + rin * 0.16 + ns * 1.45 + rin * 0.16, rin * 0.08, rin * 0.03, 4), fill=pal["c2"])


def design_c(th, c: Ctx) -> Art:
    pal = th["palette"]
    art = Art(c.W, c.H)
    art.rect(0, 0, c.W, c.H, fill=pal["c3"])
    fan_ground(art, c, mix(pal["c3"], pal["c2"], 0.16), pal["c3"], c.s / (5 if c.small else 7))
    deco_corners(art, c, pal["c2"])
    if c.small:
        badge(art, th, c.W / 2, c.H / 2, c.s * 0.41, pal)
        return art
    if c.land:
        R = c.th * 0.36
        cx = c.tx + c.tw * 0.30
        badge(art, th, cx, c.H / 2, R, pal)
        tx = c.tx + c.tw * 0.56
        tw_ = c.tw * 0.38
        panel = rrect_pts(tx - c.s * 0.04, c.H / 2 - c.th * 0.32, tw_ + c.s * 0.08, c.th * 0.64, c.s * 0.02)
        art.poly(panel, fill=pal["c3"], stroke=pal["c2"], sw=0.35)
        y = c.H / 2 - c.th * 0.32 + c.s * 0.11
        ks = max(2.1, c.s * 0.03)
        art.text(tx, y, th["kicker"], ks, pal["c2"], spacing=ks * 0.2)
        ns = fit_size(th["name"], tw_, c.s * 0.1)
        y += ns * 1.35
        art.text(tx, y, th["name"], ns, pal["paper"], bold=True)
        y += ks * 1.9
        art.text(tx, y, th["en"], fit_size(th["en"], tw_, ks * 0.9, spacing=ks * 0.15), pal["c2"], spacing=ks * 0.15)
        y += ks * 1.6
        art.line([(tx, y), (tx + tw_, y)], pal["c2"], 0.3)
        y += ks * 1.9
        if th["facts"]:
            text_block(art, tx, y, th["facts"][0]["zh"], max(2.1, c.s * 0.027), pal["paper"], tw_)
        else:
            text_block(art, tx, y, "江岸老街 · 风格化装饰纹样", max(2.1, c.s * 0.027), pal["paper"], tw_)
    else:
        R = c.tw * 0.34
        cy = c.ty + c.th * 0.36
        badge(art, th, c.W / 2, cy, R, pal)
        y = cy + R * 1.04 + c.s * 0.1
        ns = fit_size(th["name"], c.tw * 0.8, c.s * 0.11)
        art.text(c.W / 2, y, th["name"], ns, pal["paper"], anchor="c", bold=True, spacing=ns * 0.08)
        ks = c.s * 0.028
        y += ks * 2.4
        art.text(c.W / 2, y, th["en"], ks, pal["c2"], anchor="c", spacing=ks * 0.35)
        y += ks * 1.6
        art.line([(c.W / 2 - c.tw * 0.18, y), (c.W / 2 + c.tw * 0.18, y)], pal["c2"], 0.35)
        if th["facts"]:
            fs = max(2.4, c.s * 0.018)
            for ln in wrap(th["facts"][0]["zh"], fs, c.tw * 0.7):
                y += fs * 1.55
                art.text(c.W / 2, y + fs, ln, fs, pal["paper"], anchor="c")
    footer(art, c, mix(pal["paper"], pal["c3"], 0.3), th, "装饰艺术徽章", centred=True)
    return art


DESIGNERS = {"A": design_a, "B": design_b, "C": design_c}


def build(set_key: str, th: dict, tw: float, th_mm: float, bleed: float) -> Art:
    return DESIGNERS[set_key](th, Ctx(tw, th_mm, bleed))
