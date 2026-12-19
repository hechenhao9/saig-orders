"""A tiny vector-art model (mm units, origin top-left, y down) that renders to PDF (ReportLab) and SVG.

Every pattern in #22 is built from these primitives, so print files stay vector (sharp at any size, small).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

PT = 72.0 / 25.4  # points per mm

# 图案里的文字和印前标记用同一款字体：随仓库的开源字体 Noto Sans SC（SIL OFL 1.1，见 fonts/README.md），
# 这样印刷稿只嵌入这一款，和素材来源表写的一致；common/moyi/fonts.py 找不到它时才退回系统字体。
TEXT_STYLE = "print"
# SVG 不嵌字体，只写字体名：开源字体排第一，后面是各系统的常见中文字体。
SVG_FONTS = "Noto Sans SC, Source Han Sans SC, Microsoft YaHei, PingFang SC, WenQuanYi Zen Hei, sans-serif"


# ------------------------------------------------------------------ colour
def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_hex(r, g, b) -> str:
    return "#%02X%02X%02X" % (int(r), int(g), int(b))


def mix(a: str, b: str, t: float) -> str:
    ra, rb = hex_rgb(a), hex_rgb(b)
    return rgb_hex(*[ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def to_cmyk(h: str) -> tuple[float, float, float, float]:
    """Plain RGB→CMYK with light grey-component replacement (no ICC; printer should proof)."""
    r, g, b = [v / 255.0 for v in hex_rgb(h)]
    k = 1 - max(r, g, b)
    if k >= 0.999:
        return 0.0, 0.0, 0.0, 1.0
    c, m, y = [(1 - v - k) / (1 - k) for v in (r, g, b)]
    return round(c, 4), round(m, 4), round(y, 4), round(k, 4)


# ------------------------------------------------------------------ model
@dataclass
class Style:
    fill: str | None = None
    stroke: str | None = None
    sw: float = 0.3  # stroke width, mm
    cap: int = 1  # 0 butt, 1 round, 2 square
    join: int = 1


@dataclass
class Art:
    w: float
    h: float
    ops: list = field(default_factory=list)
    forms: dict = field(default_factory=dict)  # name -> Art (re-used symbols, e.g. repeat tiles)

    # primitives ---------------------------------------------------
    def rect(self, x, y, w, h, fill=None, stroke=None, sw=0.3):
        self.ops.append(("poly", [[(x, y), (x + w, y), (x + w, y + h), (x, y + h)]], Style(fill, stroke, sw), False))

    def rrect(self, x, y, w, h, r, fill=None, stroke=None, sw=0.3):
        self.ops.append(("poly", [rrect_pts(x, y, w, h, r)], Style(fill, stroke, sw), False))

    def circle(self, cx, cy, r, fill=None, stroke=None, sw=0.3):
        self.ops.append(("circle", (cx, cy, r), Style(fill, stroke, sw)))

    def poly(self, pts, fill=None, stroke=None, sw=0.3):
        self.ops.append(("poly", [list(pts)], Style(fill, stroke, sw), False))

    def path(self, subpaths, fill=None, stroke=None, sw=0.3, evenodd=True):
        """Several closed sub-paths filled together (holes via even-odd)."""
        if subpaths:
            self.ops.append(("poly", [list(s) for s in subpaths], Style(fill, stroke, sw), evenodd))

    def line(self, pts, stroke, sw=0.3, cap=1):
        self.ops.append(("line", list(pts), Style(None, stroke, sw, cap)))

    def text(self, x, y, s, size, color, anchor="l", style=TEXT_STYLE, rot=0.0, spacing=0.0, bold=False):
        """Baseline at (x, y); size = em height in mm; spacing = extra mm between characters."""
        self.ops.append(("text", (x, y, s, size, color, anchor, style, rot, spacing, bold)))

    def clip(self, pts):
        self.ops.append(("clip", [list(pts)]))

    def unclip(self):
        self.ops.append(("unclip",))

    def use(self, name, x, y, scale=1.0, rot=0.0):
        self.ops.append(("use", (name, x, y, scale, rot)))

    def define(self, name, art: "Art"):
        self.forms[name] = art


# ------------------------------------------------------------------ geometry helpers
def arc_pts(cx, cy, r, a0, a1, n=None):
    """Points on a circle, angles in degrees, y down (0° = +x, 90° = down)."""
    n = n or max(6, int(abs(a1 - a0) / 6))
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def rrect_pts(x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    if r <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    pts = []
    pts += arc_pts(x + w - r, y + r, r, -90, 0, 8)
    pts += arc_pts(x + w - r, y + h - r, r, 0, 90, 8)
    pts += arc_pts(x + r, y + h - r, r, 90, 180, 8)
    pts += arc_pts(x + r, y + r, r, 180, 270, 8)
    return pts


def arch_pts(x, y, w, h):
    """Round-headed arch: top-left at (x, y), width w, total height h."""
    r = w / 2
    return arc_pts(x + r, y + r, r, 180, 360, 20) + [(x + w, y + h), (x, y + h)]


def star_pts(cx, cy, r_out, r_in, n=4, rot=-90):
    pts = []
    for i in range(2 * n):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(rot + i * 180 / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


# ------------------------------------------------------------------ text metrics
def text_width(s: str, size_mm: float, style=TEXT_STYLE, spacing=0.0) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from moyi import fonts

    font = fonts.reportlab(style)
    return stringWidth(s, font, size_mm * PT) / PT + spacing * max(0, len(s) - 1)


def fit_size(s: str, max_w: float, size: float, style=TEXT_STYLE, spacing=0.0) -> float:
    w = text_width(s, size, style, spacing)
    return size if w <= max_w else size * max_w / w


# ------------------------------------------------------------------ PDF
def _rl_color(h):
    from reportlab.lib.colors import CMYKColor

    return CMYKColor(*to_cmyk(h))


def draw_pdf(c, art: Art, ox: float, oy: float, _forms_done: dict | None = None):
    """Draw art with its top-left corner at (ox, oy) mm from the page's bottom-left; units mm."""
    from moyi import fonts

    forms_done = {} if _forms_done is None else _forms_done
    for name, sub in art.forms.items():
        key = f"f{id(sub)}"
        if key not in forms_done:
            c.beginForm(key, lowerx=0, lowery=0, upperx=sub.w * PT, uppery=sub.h * PT)
            draw_pdf(c, sub, 0, sub.h, forms_done)
            c.endForm()
            forms_done[key] = True
    X = lambda x: (ox + x) * PT  # noqa: E731
    Y = lambda y: (oy - y) * PT  # noqa: E731
    depth = 0
    for op in art.ops:
        kind = op[0]
        if kind == "poly":
            _, subs, st, eo = op
            p = c.beginPath()
            for s in subs:
                if len(s) < 2:
                    continue
                p.moveTo(X(s[0][0]), Y(s[0][1]))
                for (px, py) in s[1:]:
                    p.lineTo(X(px), Y(py))
                p.close()
            _stroke_fill(c, st)
            c.drawPath(p, stroke=1 if st.stroke else 0, fill=1 if st.fill else 0, fillMode=1 if eo else 0)
        elif kind == "circle":
            (cx, cy, r), st = op[1], op[2]
            _stroke_fill(c, st)
            c.circle(X(cx), Y(cy), r * PT, stroke=1 if st.stroke else 0, fill=1 if st.fill else 0)
        elif kind == "line":
            pts, st = op[1], op[2]
            _stroke_fill(c, st)
            c.setLineCap(st.cap)
            p = c.beginPath()
            p.moveTo(X(pts[0][0]), Y(pts[0][1]))
            for (px, py) in pts[1:]:
                p.lineTo(X(px), Y(py))
            c.drawPath(p, stroke=1, fill=0)
        elif kind == "text":
            x, y, s, size, color, anchor, style, rot, spacing, bold = op[1]
            font = fonts.reportlab(style)
            w = text_width(s, size, style, spacing)
            dx = {"l": 0, "c": -w / 2, "r": -w}[anchor]
            c.saveState()
            c.translate(X(x), Y(y))
            if rot:
                c.rotate(-rot)
            t = c.beginText()
            t.setTextOrigin(dx * PT, 0)
            t.setFont(font, size * PT)
            t.setCharSpace(spacing * PT)
            c.setFillColor(_rl_color(color))
            if bold:
                c.setStrokeColor(_rl_color(color))
                c.setLineWidth(size * PT * 0.035)
                t.setTextRenderMode(2)
            t.textOut(s)
            c.drawText(t)
            c.restoreState()
        elif kind == "clip":
            c.saveState()
            depth += 1
            p = c.beginPath()
            for s in op[1]:
                p.moveTo(X(s[0][0]), Y(s[0][1]))
                for (px, py) in s[1:]:
                    p.lineTo(X(px), Y(py))
                p.close()
            c.clipPath(p, stroke=0, fill=0)
        elif kind == "unclip":
            if depth:
                c.restoreState()
                depth -= 1
        elif kind == "use":
            name, x, y, scale, rot = op[1]
            sub = art.forms[name]
            c.saveState()
            c.translate(X(x), Y(y))
            if rot:
                c.rotate(-rot)
            c.scale(scale, scale)
            c.translate(-sub.w / 2 * PT, -sub.h / 2 * PT)  # (x, y) is the symbol's centre
            c.doForm(f"f{id(sub)}")
            c.restoreState()
    while depth:
        c.restoreState()
        depth -= 1


def _stroke_fill(c, st: Style):
    if st.fill:
        c.setFillColor(_rl_color(st.fill))
    if st.stroke:
        c.setStrokeColor(_rl_color(st.stroke))
        c.setLineWidth(st.sw * PT)
        c.setLineJoin(st.join)
        c.setLineCap(st.cap)


# ------------------------------------------------------------------ SVG
def _d(subs, prec=2):
    out = []
    for s in subs:
        if len(s) < 2:
            continue
        out.append("M" + " L".join(f"{x:.{prec}f} {y:.{prec}f}" for x, y in s) + "Z")
    return "".join(out)


def _svg_style(st: Style) -> str:
    a = [f'fill="{st.fill or "none"}"']
    if st.stroke:
        a.append(f'stroke="{st.stroke}" stroke-width="{st.sw:.3f}" stroke-linecap="{["butt", "round", "square"][st.cap]}" stroke-linejoin="round"')
    return " ".join(a)


def _svg_body(art: Art, ids: dict) -> list[str]:
    out, depth, n = [], 0, 0
    for op in art.ops:
        kind = op[0]
        if kind == "poly":
            _, subs, st, eo = op
            rule = ' fill-rule="evenodd"' if eo else ""
            out.append(f'<path d="{_d(subs)}" {_svg_style(st)}{rule}/>')
        elif kind == "circle":
            (cx, cy, r), st = op[1], op[2]
            out.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" {_svg_style(st)}/>')
        elif kind == "line":
            pts, st = op[1], op[2]
            out.append(f'<polyline points="{" ".join(f"{x:.2f},{y:.2f}" for x, y in pts)}" {_svg_style(st)}/>')
        elif kind == "text":
            x, y, s, size, color, anchor, style, rot, spacing, bold = op[1]
            ta = {"l": "start", "c": "middle", "r": "end"}[anchor]
            tr = f' transform="rotate({rot:.2f} {x:.2f} {y:.2f})"' if rot else ""
            bw = f' stroke="{color}" stroke-width="{size * 0.035:.3f}"' if bold else ""
            ls = f' letter-spacing="{spacing:.2f}"' if spacing else ""
            out.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size:.2f}" fill="{color}" text-anchor="{ta}"{ls}{bw}{tr} '
                       f'font-family="{SVG_FONTS}">{escape(s)}</text>')
        elif kind == "clip":
            n += 1
            cid = f"c{id(art)}_{n}"
            out.append(f'<clipPath id="{cid}"><path d="{_d(op[1])}"/></clipPath><g clip-path="url(#{cid})">')
            depth += 1
        elif kind == "unclip":
            if depth:
                out.append("</g>")
                depth -= 1
        elif kind == "use":
            name, x, y, scale, rot = op[1]
            sub = art.forms[name]
            tr = f"translate({x:.2f} {y:.2f})" + (f" rotate({rot:.2f})" if rot else "") + f" scale({scale:.4f}) translate({-sub.w / 2:.2f} {-sub.h / 2:.2f})"
            out.append(f'<use href="#{ids[name]}" transform="{tr}"/>')
    out += ["</g>"] * depth
    return out


def to_svg(art: Art) -> str:
    ids = {name: f"sym_{i}" for i, name in enumerate(art.forms)}
    defs = []
    for name, sub in art.forms.items():
        defs.append(f'<symbol id="{ids[name]}" viewBox="0 0 {sub.w:.2f} {sub.h:.2f}" width="{sub.w:.2f}" height="{sub.h:.2f}" overflow="visible">')
        defs += _svg_body(sub, ids)
        defs.append("</symbol>")
    body = _svg_body(art, ids)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{art.w:.2f}mm" height="{art.h:.2f}mm" viewBox="0 0 {art.w:.2f} {art.h:.2f}">\n'
            + ("<defs>" + "\n".join(defs) + "</defs>\n" if defs else "") + "\n".join(body) + "\n</svg>\n")
