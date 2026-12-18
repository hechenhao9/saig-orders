"""Point plan (点位图) drawn once as primitives in millimetres, then written as SVG, PNG or DXF.

DXF is plain R12 (AC1009) so any CAD can open it; layers: WALL, COLUMN, DOOR, KEEPOUT, POINT, SEAT, TEXT, DIM.
"""
from __future__ import annotations

import io
import math
import time

from PIL import Image, ImageDraw

from .fonts import font
from .planner import bbox, door_rect

ZONE_COLOR = {"舞台区": "#2563eb", "观众区": "#64748b", "签到区": "#16a34a", "通道": "#dc2626", "茶歇区": "#d97706"}
KIND_FILL = {"stage": "#dbeafe", "carpet": "#fecaca", "floor": "#fde68a", "backdrop": "#1d4ed8", "signwall": "#15803d"}


def primitives(project: dict, show_keepout=True, show_dims=True) -> tuple[list[dict], tuple[float, float, float, float]]:
    v = project["venue"]
    W, D = v["width"], v["depth"]
    P: list[dict] = []
    add = P.append
    t = 240
    # grid
    for x in range(0, int(W) + 1, 1000):
        add({"t": "line", "p": [(x, 0), (x, D)], "c": "#eef2f7", "w": 8, "L": "GRID"})
    for y in range(0, int(D) + 1, 1000):
        add({"t": "line", "p": [(0, y), (W, y)], "c": "#eef2f7", "w": 8, "L": "GRID"})
    # walls with door gaps
    for wall, (a0, a1, fixed) in {"N": (0, W, 0), "S": (0, W, D), "W": (0, D, 0), "E": (0, D, W)}.items():
        gaps = sorted((d["offset"] - d["width"] / 2, d["offset"] + d["width"] / 2) for d in v["doors"] if d["wall"] == wall)
        segs, cur = [], a0 - t
        for g0, g1 in gaps:
            segs.append((cur, g0))
            cur = g1
        segs.append((cur, a1 + t))
        for s0, s1 in segs:
            if s1 <= s0:
                continue
            if wall in ("N", "S"):
                y0 = -t if wall == "N" else D
                add({"t": "rect", "r": (s0, y0, s1, y0 + t), "f": "#111827", "c": "#111827", "w": 0, "L": "WALL"})
            else:
                x0 = -t if wall == "W" else W
                add({"t": "rect", "r": (x0, s0, x0 + t, s1), "f": "#111827", "c": "#111827", "w": 0, "L": "WALL"})
    for d in v["doors"]:
        r = door_rect(v, d, 0)
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        off = {"N": (0, -700), "S": (0, 700), "W": (-700, 0), "E": (700, 0)}[d["wall"]]
        add({"t": "text", "p": (cx + off[0], cy + off[1]), "s": 380, "text": d.get("name") or "出入口",
             "c": "#b91c1c" if d.get("main") else "#6b7280", "a": "middle", "L": "DOOR"})
        if show_keepout:
            add({"t": "rect", "r": door_rect(v, d, 1500), "f": "#fee2e2", "c": "#fca5a5", "w": 10, "dash": True, "L": "KEEPOUT", "o": 0.6})
    for c in v.get("columns", []):
        add({"t": "rect", "r": (c["x"] - c["w"] / 2, c["y"] - c["h"] / 2, c["x"] + c["w"] / 2, c["y"] + c["h"] / 2),
             "f": "#4b5563", "c": "#111827", "w": 10, "L": "COLUMN"})
    pts = project.get("points", [])
    order = {"flat": 0, "floor": 1, "onstage": 2, "overhead": 3}
    for p in sorted(pts, key=lambda p: order.get(p.get("layer"), 1)):
        s0 = len(P)
        try:
            col = ZONE_COLOR.get(p.get("zone"), "#334155")
            if p["kind"] == "seats":
                for s in p.get("seats", []):
                    add({"t": "rect", "r": (s[0] - 220, s[1] - 200, s[0] + 220, s[1] + 220), "f": "#cbd5e1", "c": "#64748b", "w": 8, "L": "SEAT"})
                if p.get("seats"):
                    b = bbox(p)
                    add({"t": "text", "p": (b[0] + 60, b[1] - 120), "s": 340, "text": f"{p['code']} {p['name']} {p['qty']}座", "c": col, "a": "start", "L": "TEXT"})
                continue
            if p["kind"] == "round":
                for s in p.get("seats", []):
                    add({"t": "circle", "p": tuple(s), "r": 900, "f": "#f1f5f9", "c": "#64748b", "w": 14, "L": "SEAT"})
                    for k in range(10):
                        a = k * math.pi / 5
                        add({"t": "circle", "p": (s[0] + 1180 * math.cos(a), s[1] + 1180 * math.sin(a)), "r": 210, "f": "#cbd5e1", "c": "#64748b", "w": 8, "L": "SEAT"})
                for i, s in enumerate(p.get("seats", [])):
                    add({"t": "text", "p": (s[0], s[1] + 130), "s": 360, "text": f"{i + 1}桌", "c": "#334155", "a": "middle", "L": "TEXT"})
                continue
            b = bbox(p)
            if p["layer"] == "overhead":
                add({"t": "rect", "r": b, "f": None, "c": col, "w": 30, "dash": True, "L": "POINT"})
                add({"t": "text", "p": ((b[0] + b[2]) / 2, b[3] + 330), "s": 260, "text": p["code"], "c": col, "a": "middle", "L": "TEXT"})
                continue
            fill = KIND_FILL.get(p["kind"], "#ffffff")
            add({"t": "rect", "r": b, "f": fill, "c": col, "w": 40, "L": "POINT", "o": 0.55 if p["kind"] in ("carpet", "stage", "floor") else 1})
            if p.get("face") and p["kind"] not in ("floor",):
                # thick line on the printed face side
                th = math.radians(p["rot"])
                fx, fy = -math.sin(th), math.cos(th)
                hw = p["w"] / 2
                cx, cy = p["x"] + fx * p["d"] / 2, p["y"] + fy * p["d"] / 2
                ux, uy = math.cos(th), math.sin(th)
                add({"t": "line", "p": [(cx - ux * hw, cy - uy * hw), (cx + ux * hw, cy + uy * hw)], "c": "#f59e0b", "w": 90, "L": "POINT"})
            big = (b[2] - b[0]) > 2500
            label = f"{p['code']} {p['name']}" if (b[2] - b[0]) > 280 * (len(p['name']) + 4) else p["code"]
            ty = (b[1] + b[3]) / 2 + 120
            if p["kind"] == "stage":
                ty = b[3] - 400
            add({"t": "text", "p": ((b[0] + b[2]) / 2, ty), "s": 360 if big else 300, "text": label,
                 "c": "#ffffff" if p["kind"] in ("backdrop", "signwall") else col, "a": "middle", "L": "TEXT"})
            if p["kind"] == "backdrop":
                pass
        finally:
            for it in P[s0:]:
                it["code"] = p.get("code")
    if show_dims:
        dim = lambda a, b_, text, off, horiz: add({"t": "dim", "a": a, "b": b_, "text": text, "off": off, "h": horiz, "c": "#0f172a", "L": "DIM"})  # noqa: E731
        dim(0, W, f"{W:,.0f}", -1300, True)
        dim(0, D, f"{D:,.0f}", -1300, False)
        st = next((p for p in pts if p["kind"] == "stage"), None)
        if st:
            b = bbox(st)
            add({"t": "text", "p": ((b[0] + b[2]) / 2, b[3] - 900), "s": 300, "c": "#1e3a8a", "a": "middle", "L": "DIM",
                 "text": f"舞台 宽{st['w']:,}×深{st['d']:,} 高{st['h']}"})
        bd = next((p for p in pts if p["kind"] == "backdrop"), None)
        if bd:
            b = bbox(bd)
            add({"t": "text", "p": ((b[0] + b[2]) / 2, b[1] - 120 if b[1] > 700 else b[3] + 450), "s": 280, "c": "#1e3a8a", "a": "middle", "L": "DIM",
                 "text": f"背景板画面 {bd['face'][0]:,}×{bd['face'][1]:,}"})
    return P, (-2200, -2200, W + 2200, D + 2600)


def svg(project: dict, **kw) -> str:
    P, (x0, y0, x1, y1) = primitives(project, **kw)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {x1 - x0} {y1 - y0}" '
           f'font-family="Microsoft YaHei,PingFang SC,Noto Sans CJK SC,WenQuanYi Zen Hei,sans-serif">',
           f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="#ffffff"/>']
    for p in P:
        o = f' opacity="{p["o"]}"' if p.get("o") else ""
        if p.get("code"):
            o += f' data-code="{p["code"]}" class="pt"'
        dash = ' stroke-dasharray="120 80"' if p.get("dash") else ""
        if p["t"] == "rect":
            a, b, c, d = p["r"]
            out.append(f'<rect x="{a:.0f}" y="{b:.0f}" width="{c - a:.0f}" height="{d - b:.0f}" fill="{p["f"] or "none"}" '
                       f'stroke="{p["c"]}" stroke-width="{p["w"]}"{dash}{o}/>')
        elif p["t"] == "line":
            pts = " ".join(f"{x:.0f},{y:.0f}" for x, y in p["p"])
            out.append(f'<polyline points="{pts}" fill="none" stroke="{p["c"]}" stroke-width="{p["w"]}"{dash}{o}/>')
        elif p["t"] == "circle":
            out.append(f'<circle cx="{p["p"][0]:.0f}" cy="{p["p"][1]:.0f}" r="{p["r"]}" fill="{p["f"] or "none"}" stroke="{p["c"]}" stroke-width="{p["w"]}"{o}/>')
        elif p["t"] == "text":
            anchor = {"middle": "middle", "start": "start", "end": "end"}[p["a"]]
            out.append(f'<text x="{p["p"][0]:.0f}" y="{p["p"][1]:.0f}" font-size="{p["s"]}" fill="{p["c"]}" text-anchor="{anchor}"{o}>{_esc(p["text"])}</text>')
        elif p["t"] == "dim":
            out.extend(_svg_dim(p))
    out.append("</svg>")
    return "\n".join(out)


def _svg_dim(p):
    a, b, off, c = p["a"], p["b"], p["off"], p["c"]
    if p["h"]:
        return [f'<line x1="{a}" y1="{off}" x2="{b}" y2="{off}" stroke="{c}" stroke-width="20"/>',
                f'<line x1="{a}" y1="{off - 250}" x2="{a}" y2="{off + 250}" stroke="{c}" stroke-width="20"/>',
                f'<line x1="{b}" y1="{off - 250}" x2="{b}" y2="{off + 250}" stroke="{c}" stroke-width="20"/>',
                f'<text x="{(a + b) / 2}" y="{off - 120}" font-size="380" text-anchor="middle" fill="{c}">{p["text"]}</text>']
    return [f'<line x1="{off}" y1="{a}" x2="{off}" y2="{b}" stroke="{c}" stroke-width="20"/>',
            f'<line x1="{off - 250}" y1="{a}" x2="{off + 250}" y2="{a}" stroke="{c}" stroke-width="20"/>',
            f'<line x1="{off - 250}" y1="{b}" x2="{off + 250}" y2="{b}" stroke="{c}" stroke-width="20"/>',
            f'<text x="{off - 150}" y="{(a + b) / 2}" font-size="380" text-anchor="middle" fill="{c}" '
            f'transform="rotate(-90 {off - 150} {(a + b) / 2})">{p["text"]}</text>']


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def png(project: dict, px_per_m: float = 60, title_block=True, **kw) -> Image.Image:
    P, (x0, y0, x1, y1) = primitives(project, **kw)
    s = px_per_m / 1000
    tb = 170 if title_block else 0
    img = Image.new("RGB", (int((x1 - x0) * s), int((y1 - y0) * s) + tb), "white")
    g = ImageDraw.Draw(img, "RGBA")
    X = lambda x: (x - x0) * s  # noqa: E731
    Y = lambda y: (y - y0) * s  # noqa: E731
    for p in P:
        alpha = int(255 * p.get("o", 1))
        if p["t"] == "rect":
            a, b, c, d = p["r"]
            box = [X(a), Y(b), X(c), Y(d)]
            if p["f"]:
                g.rectangle(box, fill=_hex(p["f"]) + (alpha,))
            if p["w"]:
                g.rectangle(box, outline=_hex(p["c"]) + (alpha,), width=max(1, int(p["w"] * s)))
        elif p["t"] == "line":
            g.line([(X(x), Y(y)) for x, y in p["p"]], fill=_hex(p["c"]), width=max(1, int(p["w"] * s)))
        elif p["t"] == "circle":
            cx, cy, r = X(p["p"][0]), Y(p["p"][1]), p["r"] * s
            g.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_hex(p["f"]) if p["f"] else None, outline=_hex(p["c"]), width=max(1, int(p["w"] * s)))
        elif p["t"] == "text":
            f = font(max(9, int(p["s"] * s)))
            anchor = {"middle": "ms", "start": "ls", "end": "rs"}[p["a"]]
            g.text((X(p["p"][0]), Y(p["p"][1])), p["text"], fill=_hex(p["c"]), font=f, anchor=anchor)
        elif p["t"] == "dim":
            a, b, off = p["a"], p["b"], p["off"]
            f = font(max(10, int(380 * s)))
            if p["h"]:
                g.line([(X(a), Y(off)), (X(b), Y(off))], fill=_hex(p["c"]), width=1)
                for e in (a, b):
                    g.line([(X(e), Y(off - 250)), (X(e), Y(off + 250))], fill=_hex(p["c"]), width=1)
                g.text((X((a + b) / 2), Y(off - 120)), p["text"], fill=_hex(p["c"]), font=f, anchor="ms")
            else:
                g.line([(X(off), Y(a)), (X(off), Y(b))], fill=_hex(p["c"]), width=1)
                for e in (a, b):
                    g.line([(X(off - 250), Y(e)), (X(off + 250), Y(e))], fill=_hex(p["c"]), width=1)
                tw = int(g.textlength(p["text"], font=f)) + 4
                tmp = Image.new("RGBA", (tw, f.size + 6), (255, 255, 255, 0))
                ImageDraw.Draw(tmp).text((2, 0), p["text"], fill=_hex(p["c"]), font=f)
                tmp = tmp.rotate(90, expand=True)
                img.paste(tmp, (int(X(off - 150) - tmp.width), int(Y((a + b) / 2) - tmp.height / 2)), tmp)
    if title_block:
        _title_block(img, g, project, s)
    return img


def _title_block(img, g, project, s):
    H = img.height
    top = H - 160
    g.rectangle([0, top, img.width, H], fill=(248, 250, 252))
    g.line([(0, top), (img.width, top)], fill=(15, 23, 42), width=2)
    v = project["venue"]
    b = project.get("brief", {})
    f1, f2 = font(26, True), font(17)
    g.text((24, top + 18), f"点位图 · {b.get('title', '')}", fill=(15, 23, 42), font=f1)
    g.text((24, top + 62), f"场地：{v['name']}  {v['width'] / 1000:g}m × {v['depth'] / 1000:g}m  层高 {v.get('height', 0) / 1000:g}m   "
                           f"单位：mm   点位 {len(project.get('points', []))} 个", fill=(51, 65, 85), font=f2)
    g.text((24, top + 92), "图例：蓝=舞台区 灰=观众区 绿=签到区 红=通道 橙=茶歇区；橙色粗线=画面朝向；红色虚框=出入口 1.5m 净空；虚线框=吊挂物", fill=(71, 85, 105), font=f2)
    g.text((24, top + 122), f"生成：{time.strftime('%Y-%m-%d %H:%M')}  蜂鸟活动工作台 · 设计师可在工作台内拖动点位微调，尺寸以本图为准",
           fill=(100, 116, 139), font=f2)
    # scale bar 5m
    L = 5000 * s
    x0, y0 = img.width - L - 40, top + 40
    for i in range(5):
        g.rectangle([x0 + i * L / 5, y0, x0 + (i + 1) * L / 5, y0 + 10], fill=(15, 23, 42) if i % 2 == 0 else (255, 255, 255), outline=(15, 23, 42))
    g.text((x0, y0 + 16), "0", fill=(15, 23, 42), font=f2)
    g.text((x0 + L, y0 + 16), "5m", fill=(15, 23, 42), font=f2, anchor="ra")
    # north arrow
    nx, ny = img.width - L - 110, top + 30
    g.polygon([(nx, ny), (nx - 12, ny + 40), (nx, ny + 30), (nx + 12, ny + 40)], fill=(15, 23, 42))
    g.text((nx, ny + 46), "北", fill=(15, 23, 42), font=f2, anchor="ma")


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- DXF (R12)
def _dxf_text(s: str) -> str:
    return "".join(ch if ord(ch) < 128 else f"\\U+{ord(ch):04X}" for ch in s)


def dxf(project: dict) -> str:
    P, _ = primitives(project, show_keepout=True, show_dims=False)
    layers = ["WALL", "COLUMN", "DOOR", "KEEPOUT", "POINT", "SEAT", "TEXT", "DIM", "GRID"]
    colors = {"WALL": 7, "COLUMN": 8, "DOOR": 1, "KEEPOUT": 1, "POINT": 5, "SEAT": 9, "TEXT": 7, "DIM": 3, "GRID": 254}
    o = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC",
         "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(layers))]
    for L in layers:
        o += ["0", "LAYER", "2", L, "70", "0", "62", str(colors[L]), "6", "CONTINUOUS"]
    o += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    def line(L, a, b):
        o.extend(["0", "LINE", "8", L, "10", f"{a[0]:.1f}", "20", f"{-a[1]:.1f}", "30", "0", "11", f"{b[0]:.1f}", "21", f"{-b[1]:.1f}", "31", "0"])

    for p in P:
        L = p["L"]
        if L == "GRID":
            continue
        if p["t"] == "rect":
            a, b, c, d = p["r"]
            for e in [((a, b), (c, b)), ((c, b), (c, d)), ((c, d), (a, d)), ((a, d), (a, b))]:
                line(L, *e)
        elif p["t"] == "line":
            for i in range(len(p["p"]) - 1):
                line(L, p["p"][i], p["p"][i + 1])
        elif p["t"] == "circle":
            o.extend(["0", "CIRCLE", "8", L, "10", f"{p['p'][0]:.1f}", "20", f"{-p['p'][1]:.1f}", "30", "0", "40", f"{p['r']:.1f}"])
        elif p["t"] == "text":
            h = p["s"] * 0.8
            al = {"start": "0", "middle": "1", "end": "2"}[p["a"]]
            o.extend(["0", "TEXT", "8", L, "10", f"{p['p'][0]:.1f}", "20", f"{-p['p'][1]:.1f}", "30", "0", "40", f"{h:.0f}",
                      "1", _dxf_text(p["text"]), "72", al, "11", f"{p['p'][0]:.1f}", "21", f"{-p['p'][1]:.1f}", "31", "0"])
    o += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(o) + "\n"
