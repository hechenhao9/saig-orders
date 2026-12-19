"""The layout agent of #26: brief text -> structured needs -> points on the floor plan -> checks -> BOM -> quote.

Everything is in millimetres in the room frame: origin at the room's north-west inner corner, x to the east,
y to the south. Each point has a centre (x, y), a footprint w (along its own width axis) x d (depth), a
rotation `rot` (0/90/180/270, clockwise on the plan, 0 = width along +x and front facing +y/south) and,
for printed items, a print face [width, height].
"""
from __future__ import annotations

import math
import re
import time
from decimal import Decimal

from . import catalog
from .money import D, daxie, line_amount, pct, round_area, to_fen

# ---------------------------------------------------------------- brief
EVENT_TYPES = [
    ("banquet", "年会/晚宴", ["年会", "晚宴", "答谢", "宴会", "团拜", "婚", "庆功"]),
    ("launch", "发布会", ["发布会", "新品", "上市", "签约"]),
    ("forum", "论坛/会议", ["论坛", "会议", "沙龙", "培训", "讲座", "峰会", "研讨"]),
    ("ceremony", "开幕式", ["开幕", "启动", "揭牌", "开业", "典礼", "仪式", "闭幕", "颁奖"]),
]
TYPE_NAME = {k: n for k, n, _ in EVENT_TYPES}
COLORS = [
    ("科技蓝", "#1d4ed8", ["科技蓝", "蓝"]), ("中国红", "#c8102e", ["中国红", "红"]), ("金", "#c9a227", ["金"]),
    ("绿", "#15803d", ["绿"]), ("紫", "#6d28d9", ["紫"]), ("橙", "#ea580c", ["橙"]), ("青", "#0e7490", ["青"]),
    ("粉", "#db2777", ["粉"]), ("黑", "#111827", ["黑"]), ("白", "#f8fafc", ["白"]),
]
STYLES = ["科技", "国潮", "简约", "喜庆", "商务", "清新", "复古", "极简", "未来"]
NEEDS = {
    "signin": ["签到"], "photowall": ["拍照", "签名墙", "合影", "打卡墙", "拍照墙"], "tea": ["茶歇", "咖啡", "点心"],
    "carpet": ["红毯", "地毯"], "flags": ["吊旗"], "roadguide": ["路引"], "livestream": ["直播"],
}


def parse_brief(text: str) -> dict:
    """Pull the event facts out of a client's message. Returns the brief plus what is still missing."""
    t = (text or "").strip()
    b: dict = {"raw": t}
    m = re.search(r"(\d{2,5})\s*(?:人|位|名|个人|来宾|嘉宾)", t) or re.search(r"(?:人数|规模)\D{0,4}(\d{2,5})", t)
    b["guests"] = int(m.group(1)) if m else None
    b["type"] = None
    for k, _, kws in EVENT_TYPES:
        if any(w in t for w in kws):
            b["type"] = k
            break
    m = re.search(r"[「“\"《『'‘]([^」”\"》』'’]{2,40})[」”\"》』'’]", t)
    b["title"] = m.group(1).strip() if m else None
    m = re.search(r"(\d{4}[年./-])?\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*[日号]?", t)
    b["date"] = (f"{m.group(1)[:4]}年" if m.group(1) else "") + f"{int(m.group(2))}月{int(m.group(3))}日" if m else None
    cols = []
    for name, hexv, kws in COLORS:
        for kw in kws:
            i = t.find(kw)
            if i >= 0 and name not in [c[0] for c in cols]:
                cols.append((i, name, hexv))
                break
    cols = [(n, h) for _, n, h in sorted((i, n, h) for i, n, h in cols)]
    if len(cols) >= 2 and cols[0][0] == "中国红" and cols[1][0] == "金":
        pass
    b["colors"] = [h for _, h in cols[:2]]
    b["color_names"] = [n for n, _ in cols[:2]]
    b["style"] = next((s for s in STYLES if s in t), None)
    m = re.search(r"预算\D{0,6}(\d+(?:\.\d+)?)\s*(万|w|W|千|k|K|元)?", t) or re.search(r"(\d+(?:\.\d+)?)\s*(万|w|W)\s*(?:元|左右|以内|预算)", t)
    if m:
        v = D(m.group(1))
        unit = (m.group(2) or "元").lower()
        b["budget_fen"] = int(v * (1000000 if unit in ("万", "w") else 100000 if unit in ("千", "k") else 100))
    else:
        b["budget_fen"] = None
    m = re.search(r"(?:在|地点[:：]?|场地[:：]?)\s*([\u4e00-\u9fa5A-Za-z0-9]{2,16}?(?:会场|大厅|厅|中心|酒店|广场|馆|会议室|礼堂))", t)
    b["place"] = m.group(1) if m else None
    b["needs"] = sorted(k for k, kws in NEEDS.items() if any(w in t for w in kws))
    if "不要红毯" in t or "不需要红毯" in t:
        b["needs"] = [n for n in b["needs"] if n != "carpet"]
    return complete_brief(b)


def complete_brief(b: dict) -> dict:
    """Fill defaults and list the questions the agent would ask the client."""
    questions = []
    if not b.get("guests"):
        questions.append(("guests", "来宾大约多少人？（先按 100 人出方案）"))
        b["guests"] = 100
    if not b.get("type"):
        questions.append(("type", "是什么类型的活动：开幕式、发布会、论坛会议还是年会晚宴？（先按开幕式）"))
        b["type"] = "ceremony"
    if not b.get("title"):
        questions.append(("title", "主视觉上的活动标题是什么？（先用占位标题，设计师可改）"))
        b["title"] = f"{TYPE_NAME.get(b['type'], '活动')}主视觉标题"
    if not b.get("date"):
        questions.append(("date", "活动日期？（影响画面上的日期和施工排期）"))
        b["date"] = ""
    if not b.get("colors"):
        questions.append(("colors", "有指定主色或 VI 色吗？（先按科技蓝）"))
        b["colors"] = ["#1d4ed8"]
        b["color_names"] = ["科技蓝"]
    if len(b["colors"]) == 1:
        accent = {"#c8102e": "#c9a227", "#1d4ed8": "#22d3ee", "#c9a227": "#7c2d12"}.get(b["colors"][0], "#f59e0b")
        b["colors"] = [b["colors"][0], accent]
    if not b.get("budget_fen"):
        questions.append(("budget", "预算大概多少？（没有预算就按标准配置报价）"))
    b.setdefault("style", None)
    b["style"] = b.get("style") or ("国潮" if b["type"] == "banquet" else "科技")
    b["questions"] = [q for _, q in questions]
    b["type_name"] = TYPE_NAME.get(b["type"], b["type"])
    # what to build follows the type unless the client said otherwise
    needs = set(b.get("needs") or [])
    needs |= {"signin"}
    if b["type"] in ("ceremony", "banquet"):
        needs |= {"carpet", "roadguide", "photowall"}
    if b["type"] in ("launch", "forum"):
        needs |= {"tea", "photowall"}
    b["needs"] = sorted(needs)
    return b


# ---------------------------------------------------------------- venue geometry
WALLS = ("N", "E", "S", "W")
OPPOSITE = {"N": "S", "S": "N", "E": "W", "W": "E"}
THETA = {"N": 0, "E": 90, "S": 180, "W": 270}


def wall_len(v: dict, wall: str) -> int:
    return v["width"] if wall in ("N", "S") else v["depth"]


def door_rect(v: dict, d: dict, keep: int = 0) -> tuple[float, float, float, float]:
    """Axis-aligned rect (x0, y0, x1, y1) of the door opening, grown `keep` mm into the room (keep-out zone)."""
    W, Dp = v["width"], v["depth"]
    a, b = d["offset"] - d["width"] / 2, d["offset"] + d["width"] / 2
    pad = 300 if keep else 0
    if d["wall"] == "N":
        return (a - pad, 0, b + pad, keep)
    if d["wall"] == "S":
        return (a - pad, Dp - keep, b + pad, Dp)
    if d["wall"] == "W":
        return (0, a - pad, keep, b + pad)
    return (W - keep, a - pad, W, b + pad)


class Frame:
    """Local frame: stage wall at v=0, u runs along it; maps to the room frame."""

    def __init__(self, venue: dict, stage_wall: str):
        self.v, self.s = venue, stage_wall
        W, Dp = venue["width"], venue["depth"]
        self.W, self.Dp = W, Dp
        self.Wl, self.Dl = (W, Dp) if stage_wall in ("N", "S") else (Dp, W)
        self.theta = THETA[stage_wall]

    def to_room(self, u, v):
        W, Dp = self.W, self.Dp
        return {"N": (u, v), "S": (W - u, Dp - v), "W": (v, Dp - u), "E": (W - v, u)}[self.s]

    def to_local(self, x, y):
        W, Dp = self.W, self.Dp
        return {"N": (x, y), "S": (W - x, Dp - y), "W": (Dp - y, x), "E": (y, W - x)}[self.s]

    def door_u(self, d):
        """Position of a door's centre along u if it is on the entrance (opposite) wall."""
        W, Dp = self.W, self.Dp
        if d["wall"] in ("N", "S"):
            x, y = d["offset"], (0 if d["wall"] == "N" else Dp)
        else:
            x, y = (0 if d["wall"] == "W" else W), d["offset"]
        return self.to_local(x, y)


def bbox(p: dict) -> tuple[float, float, float, float]:
    w, d = (p["w"], p["d"]) if p["rot"] % 180 == 0 else (p["d"], p["w"])
    return (p["x"] - w / 2, p["y"] - d / 2, p["x"] + w / 2, p["y"] + d / 2)


def overlap(a, b, gap=0.0) -> bool:
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def col_rect(c: dict):
    return (c["x"] - c["w"] / 2, c["y"] - c["h"] / 2, c["x"] + c["w"] / 2, c["y"] + c["h"] / 2)


# layers: floor items collide with each other, columns and door keep-outs; flat (carpet, floor stickers)
# and overhead (flags) and on-stage items do not block the floor.
LAYER = {"floor": "floor", "flat": "flat", "overhead": "overhead", "onstage": "onstage"}


# ---------------------------------------------------------------- layout
class Layout:
    CLEAR_COL = 300   # 物料与结构柱净距
    DOOR_KEEP = 1500  # 出入口前保持通畅的进深

    def __init__(self, venue: dict, brief: dict):
        self.venue, self.brief = venue, brief
        main = next((d for d in venue["doors"] if d.get("main")), venue["doors"][0] if venue["doors"] else None)
        self.main = main
        stage_wall = venue.get("stage_wall") or (OPPOSITE[main["wall"]] if main else "N")
        self.f = Frame(venue, stage_wall)
        self.points: list[dict] = []
        self.seq: dict[str, int] = {}
        self.warnings: list[str] = []
        self.blockers = [col_rect(c) for c in venue.get("columns", [])]
        self.keepouts = [door_rect(venue, d, self.DOOR_KEEP) for d in venue["doors"]]

    # -- helpers
    def code(self, zone_letter: str) -> str:
        self.seq[zone_letter] = self.seq.get(zone_letter, 0) + 1
        return f"{zone_letter}{self.seq[zone_letter]:02d}"

    def make(self, kind, name, zone, u, v, w, d, h, face=None, rot_local=0, layer="floor", qty=1, elev=0, **kw):
        x, y = self.f.to_room(u, v)
        p = {"kind": kind, "name": name, "zone": zone, "x": round(x), "y": round(y), "w": round(w), "d": round(d),
             "h": round(h), "rot": (self.f.theta + rot_local) % 360, "face": face, "qty": qty, "layer": layer,
             "elev": elev, **kw}
        return p

    def free(self, p: dict) -> bool:
        if p["layer"] != "floor":
            return True
        bb = bbox(p)
        if bb[0] < 0 or bb[1] < 0 or bb[2] > self.venue["width"] or bb[3] > self.venue["depth"]:
            return False
        if any(overlap(bb, c, self.CLEAR_COL) for c in self.blockers):
            return False
        if any(overlap(bb, k) for k in self.keepouts):
            return False
        for q in self.points:
            if q["layer"] == "floor" and q is not p and q["kind"] != "seats" and overlap(bb, bbox(q), 100):
                return False
        return True

    def place(self, zone_letter, candidates, fallback=True, **spec) -> dict | None:
        """Try candidate (u, v) positions in order; keep the first that does not collide."""
        for (u, v) in candidates:
            p = self.make(u=u, v=v, **spec)
            if self.free(p):
                p["code"] = self.code(zone_letter)
                self.points.append(p)
                return p
        if not fallback:
            return None
        # fallback: nearest free spot on a 300mm grid within 7m of the preferred position
        u0, v0 = candidates[0]
        grid = [(u0 + i * 300, v0 + j * 300) for i in range(-23, 24) for j in range(-23, 24)]
        grid.sort(key=lambda c: (c[0] - u0) ** 2 + (c[1] - v0) ** 2)
        for (u, v) in grid:
            if not (0 < u < self.f.Wl and 0 < v < self.f.Dl):
                continue
            p = self.make(u=u, v=v, **spec)
            if self.free(p):
                p["code"] = self.code(zone_letter)
                self.points.append(p)
                return p
        self.warnings.append(f"{spec['name']} 找不到不冲突的位置，未放置（请在点位图上手动放置）")
        return None

    @staticmethod
    def slide(u, v, du=0, dv=0, n=12):
        """Candidates around (u, v): the point itself, then alternating steps either side."""
        out = [(u, v)]
        for i in range(1, n + 1):
            for s in (1, -1):
                out.append((u + s * i * du, v + s * i * dv))
        return out

    # -- the plan
    def run(self) -> dict:
        b, f = self.brief, self.f
        Wl, Dl = f.Wl, f.Dl
        H = self.venue.get("height", 4500)
        n = int(b["guests"])
        banquet = b["type"] == "banquet"
        main_u = f.door_u(self.main)[0] if self.main else Wl / 2
        door_w = self.main["width"] if self.main else 2000

        # A 舞台区 ------------------------------------------------------
        stage_w = min(Wl - 2400, max(6000, round(Wl * 0.5 / 500) * 500))
        stage_d = 3000 if n < 80 else 4000 if n < 200 else 5000
        stage_h = 400 if n < 120 else 600
        bd_w = min(stage_w, 12000, max(4000, round(stage_w * 0.85 / 500) * 500))
        bd_h = min(4000, H - 600 - stage_h, max(2500, round(bd_w * 0.45 / 250) * 250))
        cu = Wl / 2
        aisle = 2400 if "roadguide" in b["needs"] else 1500
        # keep the main aisle clear of columns: shift it sideways by the smallest amount that works
        def aisle_hits(c_u):
            for c in self.venue.get("columns", []):
                cu_, cv_ = f.to_local(c["x"], c["y"])
                half = max(c["w"], c["h"]) / 2 + self.CLEAR_COL
                if abs(cu_ - c_u) < aisle / 2 + half and cv_ > 300 + stage_d + 600:
                    return True
            return False
        for shift in [0] + [s * k * 250 for k in range(1, 20) for s in (1, -1)]:
            if not aisle_hits(cu + shift):
                break
        else:
            shift = 0
        if shift:
            self.warnings.append(f"主通道避让结构柱，向{'右' if shift > 0 else '左'}偏 {abs(shift)}mm")
        cu = cu + shift
        stage_d += 600  # the backdrop truss stands on the back 600mm of the stage
        stage = None
        while stage is None and stage_w >= 4000:
            stage = self.place("A", self.slide(cu, 300 + stage_d / 2, du=250), fallback=False, kind="stage", name="舞台",
                               zone="舞台区", w=stage_w, d=stage_d, h=stage_h)
            if stage is None:
                stage_w -= 1000  # columns in the way: a narrower stage
        if stage is None:
            self.warnings.append("舞台区有结构柱挡住，放不下 4m 宽的舞台：请在点位图上手动放置")
        else:
            bd_w = min(bd_w, stage_w)
        if stage:
            cu = f.to_local(stage["x"], stage["y"])[0]
        self.place("A", [(cu, 600)], kind="backdrop", name="主背景板", zone="舞台区", w=bd_w, d=600, h=bd_h,
                   face=[bd_w, bd_h], elev=stage_h, layer="onstage")
        stage_front = 300 + stage_d
        if stage:
            self.place("A", [(cu + stage_w * 0.32, 300 + stage_d * 0.45)], kind="podium", name="讲台", zone="舞台区",
                       w=600, d=500, h=1100, layer="onstage", elev=stage_h)
            for side, s in (("左", -1), ("右", 1)):
                self.place("A", self.slide(cu + s * (stage_w / 2 + 600), 300 + stage_d * 0.3, dv=300, n=4),
                           kind="speaker", name=f"音响（{side}）", zone="舞台区", w=600, d=600, h=1800)
            for side, s in (("左", -1), ("右", 1)):
                self.place("A", self.slide(cu + s * (stage_w / 2 + 600), stage_front - 400, dv=300, n=4),
                           kind="light", name=f"灯光架（{side}）", zone="舞台区", w=600, d=600, h=3000)
            for side, s in (("左", -1), ("右", 1)):
                self.place("D", self.slide(cu + s * (stage_w / 2 - 600), stage_front + 700, du=-s * 300, n=6),
                           kind="rollup", name=f"舞台侧易拉宝（{side}）", zone="舞台区", w=800, d=400, h=2000,
                           face=[800, 2000])

        # B 观众区 ------------------------------------------------------
        side = 1200
        entry_zone = 4800 if Dl > 20000 else 4000 if Dl > 14000 else 3200
        v0, v_end = stage_front + (2000 if banquet else 2500), Dl - entry_zone
        seats_total = 0
        tables = 0
        vip_row = 0
        if banquet:
            tables_needed = math.ceil(n / 10)

            def table_spots(spacing, gap_stage, ez):
                pos, v = [], stage_front + gap_stage + 900
                while v + 1400 <= Dl - ez:
                    for blk in (-1, 1):
                        u = cu + blk * (aisle / 2 + 1500)
                        while side + 900 <= u <= Wl - side - 900:
                            pos.append((abs(u - cu) + (v - v0) * 0.8, u, v))
                            u += blk * spacing
                    v += spacing
                pos.sort()
                got = []
                for _, u, v in pos:
                    if len(got) >= tables_needed:
                        break
                    x, y = f.to_room(u, v)
                    bb = (x - 1450, y - 1450, x + 1450, y + 1450)
                    if any(overlap(bb, c, self.CLEAR_COL) for c in self.blockers) or any(overlap(bb, k) for k in self.keepouts):
                        continue
                    got.append([round(x), round(y)])
                return got

            chosen = []
            for spacing, gap_stage, ez in ((3000, 2000, entry_zone), (2900, 2000, min(entry_zone, 3000)), (2900, 2000, 2500)):
                got = table_spots(spacing, gap_stage, ez)
                if len(got) > len(chosen):
                    chosen = got
                if len(chosen) >= tables_needed:
                    break
            if len(chosen) < tables_needed:
                self.warnings.append(f"场地最多摆 {len(chosen)} 桌（{len(chosen) * 10} 人），少于来宾 {n} 人：建议减少桌数或换更大的场地")
            if chosen:
                us = [f.to_local(*c) for c in chosen]
                umin, umax = min(a for a, _ in us), max(a for a, _ in us)
                vmin, vmax = min(b_ for _, b_ in us), max(b_ for _, b_ in us)
                p = self.make("round", "宴会区圆桌", "观众区", (umin + umax) / 2, (vmin + vmax) / 2,
                              umax - umin + 3000, vmax - vmin + 3000, 750, layer="flat", qty=len(chosen))
                p["code"] = self.code("B")
                p["seats"] = chosen
                self.points.append(p)
                self.keepouts += [(c[0] - 1450, c[1] - 1450, c[0] + 1450, c[1] + 1450) for c in chosen]
                chairs = self.make("seats", "宴会椅", "观众区", (umin + umax) / 2, (vmin + vmax) / 2, 0, 0, 900,
                                   layer="flat", qty=len(chosen) * 10)
                chairs["code"] = self.code("B")
                chairs["seats"] = []
                self.points.append(chairs)
                seats_total = len(chosen) * 10
                tables = len(chosen)
        else:
            def seat_rows(gap_stage, ez):
                rows, v = [], stage_front + gap_stage
                while v + 450 <= Dl - ez:
                    row = []
                    for blk in (-1, 1):
                        inner = cu + blk * aisle / 2
                        outer = side if blk < 0 else Wl - side
                        us, pos_ = [], 250
                        while pos_ + 250 <= abs(outer - inner):
                            us.append(inner + blk * pos_)
                            pos_ += 500
                            if len(us) % 14 == 0:
                                pos_ += 1200  # a cross aisle at most every 14 seats (疏散)
                        for u in us:
                            x, y = f.to_room(u, v)
                            bb = (x - 250, y - 250, x + 250, y + 250)
                            if any(overlap(bb, c, self.CLEAR_COL) for c in self.blockers):
                                continue
                            if any(overlap(bb, kk) for kk in self.keepouts):
                                continue
                            row.append((blk, round(x), round(y)))
                    rows.append(row)
                    v += 900
                return rows

            rows = []
            for gap_stage, ez in ((2500, entry_zone), (2300, min(entry_zone, 3200)), (2300, 2600)):
                got = seat_rows(gap_stage, ez)
                if sum(map(len, got)) > sum(map(len, rows)):
                    rows = got
                if sum(map(len, rows)) >= n:
                    break
            chosen = {-1: [], 1: []}
            for r_i, row in enumerate(rows):
                if seats_total >= n:
                    break
                take = row[: max(0, n - seats_total)] if seats_total + len(row) > n else row
                # keep the row symmetric when it is the last one: take from the aisle outwards on both sides
                if take is not row:
                    left = [s for s in row if s[0] < 0]
                    right = [s for s in row if s[0] > 0]
                    need = n - seats_total
                    take = left[: (need + 1) // 2] + right[: need // 2]
                for blk, x, y in take:
                    chosen[blk].append([x, y])
                seats_total += len(take)
                if r_i == 0:
                    vip_row = len(take)
            if seats_total < n:
                self.warnings.append(f"场地最多排 {seats_total} 座，少于来宾 {n} 人：建议改为站席或换更大的场地")
            for blk, nm in ((-1, "左区座椅"), (1, "右区座椅")):
                pts = chosen[blk]
                if not pts:
                    continue
                us = [f.to_local(*c) for c in pts]
                umin, umax = min(a for a, _ in us), max(a for a, _ in us)
                vmin, vmax = min(b_ for _, b_ in us), max(b_ for _, b_ in us)
                p = self.make("seats", nm, "观众区", (umin + umax) / 2, (vmin + vmax) / 2, umax - umin + 500,
                              vmax - vmin + 500, 900, layer="flat", qty=len(pts))
                p["code"] = self.code("B")
                p["seats"] = pts
                self.points.append(p)
                self.keepouts += [(c[0] - 250, c[1] - 250, c[0] + 250, c[1] + 450) for c in pts]
            tables = 0

        # E 通道：红毯 + 路引 -------------------------------------------------
        carpet_from, carpet_to = stage_front + 200, Dl - 300
        if "carpet" in b["needs"]:
            L = carpet_to - carpet_from
            p = self.make("carpet", "主通道红毯", "通道", cu, (carpet_from + carpet_to) / 2, 1500, L, 5, layer="flat")
            p["code"] = self.code("E")
            self.points.append(p)
            self.keepouts.append(bbox(p))  # nothing stands on the carpet
        if "roadguide" in b["needs"]:
            v = v0
            k = 0
            while v <= v_end and k < 16:
                for s in (-1, 1):
                    self.place("E", [(cu + s * (aisle / 2 - 250), v)], kind="roadguide", name="路引", zone="通道", fallback=False,
                               w=300, d=300, h=1200)
                v += 2700
                k += 2

        # C 签到区（入口） ----------------------------------------------------
        p = self.make("floor", "入口地贴", "签到区", main_u, Dl - 2300, 1200, 1200, 2, face=[1200, 1200], layer="flat")
        p["code"] = self.code("E")
        self.points.append(p)
        self.keepouts.append(bbox(p))
        side_sign = 1 if main_u < Wl / 2 else -1          # put the desk on the room-centre side of the door
        desk_u = main_u + side_sign * (door_w / 2 + 2900)
        desk = self.place("C", self.slide(desk_u, Dl - 2800, du=side_sign * 400, dv=-300), kind="desk", name="签到台",
                          zone="签到区", w=3600, d=600, h=750, qty=2, rot_local=180)
        if desk:
            du_, dv_ = f.to_local(desk["x"], desk["y"])
            self.place("D", self.slide(du_ + side_sign * 2300, dv_, du=side_sign * 300), kind="guide", name="签到指引牌",
                       zone="签到区", w=600, d=400, h=1600, face=[600, 1600])
        if "photowall" in b["needs"]:
            pw_u = main_u - side_sign * (door_w / 2 + 3200)
            pw_u = min(max(pw_u, 1700), Wl - 1700)
            self.place("C", self.slide(pw_u, Dl - 500, du=-side_sign * 400, dv=-500, n=22), kind="signwall",
                       name="签到拍照墙", zone="签到区", w=3000, d=500, h=2400, face=[3000, 2400], rot_local=180)
        for s, nm in ((-1, "左"), (1, "右")):
            self.place("D", self.slide(main_u + s * (door_w / 2 + 700), Dl - 1900, du=s * 200, dv=-200, n=6),
                       kind="rollup", name=f"入口易拉宝（{nm}）", zone="签到区", w=800, d=400, h=2000, face=[800, 2000])
        self.place("D", self.slide(main_u, Dl + 600, n=0) + self.slide(main_u + side_sign * (door_w / 2 + 1500), Dl - 1700, du=side_sign * 300), kind="xbanner",
                   name="门口门型展架", zone="签到区", w=800, d=500, h=1800, face=[800, 1800])
        if "tea" in b["needs"]:
            tea_u = Wl - 600 if side_sign > 0 else 600
            tea = self.place("C", self.slide(tea_u - side_sign * 0, Dl - entry_zone - 1200, dv=-600, n=16), kind="tea",
                             name="茶歇台", zone="茶歇区", w=600, d=3600, h=750, qty=2)
            if tea:
                tu, tv = f.to_local(tea["x"], tea["y"])
                self.place("D", self.slide(tu - side_sign * 900, tv - 2400, dv=-300), kind="guide", name="茶歇指引牌",
                           zone="茶歇区", w=600, d=400, h=1600, face=[600, 1600])

        # E 吊旗 ---------------------------------------------------------------
        if H >= 3500:
            v, k = v0, 0
            while v <= v_end and k < 20:
                for s in (-1, 1):
                    x, y = f.to_room(cu + s * (Wl / 2 - 700), v)
                    p = self.make("flag", "吊旗", "通道", cu + s * (Wl / 2 - 700), v, 600, 60, 900, face=[600, 900],
                                  layer="overhead", elev=min(H - 1100, 2800))
                    p["code"] = self.code("E")
                    self.points.append(p)
                    k += 1
                v += 3000

        # printed small items
        badge_qty = int(math.ceil(n * 1.1))
        card_qty = tables if banquet else max(vip_row, 1)
        stats = {"guests": n, "seats": seats_total, "tables": tables, "vip_row": vip_row,
                 "badge_qty": badge_qty, "card_qty": card_qty, "stage_wall": f.s,
                 "stage_area_m2": str(round_area(stage_w, stage_d)) if stage else "0"}
        self.extras = [
            {"kind": "badge", "name": "嘉宾证", "face": [90, 130], "qty": badge_qty, "zone": "签到区"},
            {"kind": "tablecard", "name": "桌卡" if banquet else "座位牌（嘉宾席）", "face": [200, 100], "qty": card_qty, "zone": "观众区"},
        ]
        return {"points": self.points, "extras": self.extras, "warnings": self.warnings, "stats": stats}


def checks(venue: dict, points: list[dict], brief: dict, stats: dict) -> list[dict]:
    """Verify the plan against the venue: every item inside, column clearance, exits clear, aisles, seats."""
    out = []
    W, Dp = venue["width"], venue["depth"]
    floor = [p for p in points if p.get("layer") == "floor"]

    def add(name, ok, detail, codes=()):
        out.append({"name": name, "ok": bool(ok), "detail": detail, "codes": list(codes)})

    outside = [p["code"] for p in points if p.get("layer") in ("floor", "flat") and p["kind"] not in ("seats", "round")
               and (lambda b: b[0] < -1 or b[1] < -1 or b[2] > W + 1 or b[3] > Dp + 1)(bbox(p))]
    add("所有物料都在场地内", not outside, "全部在墙内" if not outside else "超出墙线：" + "、".join(outside), outside)
    cols = [col_rect(c) for c in venue.get("columns", [])]
    bad = [p["code"] for p in floor if any(overlap(bbox(p), c, Layout.CLEAR_COL - 1) for c in cols)]
    seat_hits = sum(1 for p in points if p["kind"] in ("seats", "round") for s in p.get("seats", [])
                    if any(overlap((s[0] - 250, s[1] - 250, s[0] + 250, s[1] + 250), c, Layout.CLEAR_COL - 1) for c in cols))
    add(f"与结构柱净距 ≥ {Layout.CLEAR_COL}mm（{len(cols)} 根柱）", not bad and not seat_hits,
        "无冲突" if not bad and not seat_hits else f"冲突：{'、'.join(bad)} 座位 {seat_hits} 个", bad)
    keeps = [door_rect(venue, d, Layout.DOOR_KEEP) for d in venue["doors"]]
    bad = [p["code"] for p in floor if any(overlap(bbox(p), k) for k in keeps)]
    add(f"{len(venue['doors'])} 个出入口前 {Layout.DOOR_KEEP}mm 内无物料", not bad, "全部通畅" if not bad else "堵住出入口：" + "、".join(bad), bad)
    pairs = []
    for i, a in enumerate(floor):
        for b_ in floor[i + 1:]:
            if overlap(bbox(a), bbox(b_), -1):
                pairs.append(f"{a['code']}/{b_['code']}")
    add("物料之间不重叠", not pairs, "无重叠" if not pairs else "重叠：" + "、".join(pairs[:6]), [])
    H = venue.get("height", 4500)
    tall = [p["code"] for p in points if p.get("h", 0) + p.get("elev", 0) > H - 300 and p.get("layer") != "overhead"]
    add(f"高度低于层高 {H}mm 减 300mm", not tall, "全部满足" if not tall else "过高：" + "、".join(tall), tall)
    add("座位 ≥ 来宾人数", stats["seats"] >= stats["guests"], f"座位 {stats['seats']} / 来宾 {stats['guests']}")
    stage = next((p for p in points if p["kind"] == "stage"), None)
    rounds = [s for p in points if p["kind"] == "round" for s in p.get("seats", [])]
    seats = [s for p in points if p["kind"] == "seats" for s in p.get("seats", [])]
    if stage and (seats or rounds):
        sb = bbox(stage)
        gap = lambda s, r: math.hypot(max(sb[0] - s[0], 0, s[0] - sb[2]), max(sb[1] - s[1], 0, s[1] - sb[3])) - r  # noqa: E731
        if rounds:
            dist = min(gap(s, 1400) for s in rounds)
            add("宴会桌椅距舞台 ≥ 1500mm", dist >= 1499, f"最近 {int(dist)}mm")
        else:
            dist = min(gap(s, 250) for s in seats)
            add("第一排距舞台 ≥ 2000mm", dist >= 1999, f"最近 {int(dist)}mm")
    return out


# ---------------------------------------------------------------- BOM & quote
def _spec(w, h) -> str:
    return f"{int(w)}×{int(h)}mm"


def bom(points: list[dict], extras: list[dict], prices: dict | None = None) -> list[dict]:
    """Material list grouped by kind and size: 编号、名称、规格、材质、数量、单位、单件面积、点位."""
    pk = catalog.by_kind(prices)
    groups: dict[tuple, dict] = {}
    items = list(points) + [dict(e, code="", layer="extra") for e in extras]
    for p in items:
        it = pk.get(p["kind"])
        if not it:
            continue
        if p["kind"] in ("backdrop", "signwall", "floor"):
            size = tuple(p["face"])
        elif p["kind"] in ("stage", "carpet"):
            size = (p["w"], p["d"])
        elif p.get("face"):
            size = tuple(p["face"])
        else:
            size = None
        key = (p["kind"], size)
        g = groups.setdefault(key, {"kind": p["kind"], "code": it["code"], "name": it["name"], "unit": it["unit"],
                                    "material": it["material"], "spec": _spec(*size) if size else "", "size": list(size) if size else None,
                                    "qty": 0, "points": [], "print": it.get("print"), "zone": p.get("zone", "")})
        g["qty"] += int(p.get("qty", 1))
        if p.get("code"):
            g["points"].append(p["code"])
    out = []
    counters: dict[str, int] = {}
    order = [it["kind"] for it in (prices or catalog.load_prices())["items"]]
    for g in sorted(groups.values(), key=lambda g: (order.index(g["kind"]) if g["kind"] in order else 99, g["spec"])):
        counters[g["code"]] = counters.get(g["code"], 0) + 1
        g["item_no"] = f"{g['code']}-{counters[g['code']]:02d}"
        if g["unit"] == "㎡" and g["size"]:
            g["area_each"] = str(round_area(*g["size"]))
        out.append(g)
    return out


def quote(bom_lines: list[dict], prices: dict | None = None, stats: dict | None = None) -> dict:
    prices = prices or catalog.load_prices()
    pk = catalog.by_kind(prices)
    lines = []
    print_area = Decimal(0)
    for g in bom_lines:
        it = pk[g["kind"]]
        price = to_fen(it["price"])
        area = D(g["area_each"]) if g.get("area_each") else None
        amt = line_amount(g["qty"], price, area)
        if area is not None and g.get("print"):
            print_area += area * g["qty"]
        lines.append({"item_no": g["item_no"], "name": g["name"], "spec": g["spec"], "material": g["material"],
                      "unit": g["unit"], "qty": g["qty"], "area_each": g.get("area_each", ""),
                      "price_fen": price, "amount_fen": amt, "points": g.get("points", [])})
    stats = stats or {}
    stage_area = D(stats.get("stage_area_m2", "0"))
    seats = int(stats.get("seats", 0))
    labor_days = 2 + math.ceil(print_area / 40) + math.ceil(stage_area / 30) + math.ceil(seats / 150)
    trucks = 1 + (1 if stage_area > 40 or seats > 200 else 0)
    for kind, qty, spec in (("design", 1, "主视觉 + 延展"), ("labor", labor_days, f"按画面 {print_area}㎡、舞台 {stage_area}㎡、座位 {seats} 估算"), ("transport", trucks, "市内往返")):
        it = pk.get(kind)
        if not it:
            continue
        price = to_fen(it["price"])
        lines.append({"item_no": f"{it['code']}-01", "name": it["name"], "spec": spec, "material": it["material"],
                      "unit": it["unit"], "qty": qty, "area_each": "", "price_fen": price,
                      "amount_fen": line_amount(qty, price), "points": []})
    return totals(lines, prices)


def totals(lines: list[dict], prices: dict) -> dict:
    subtotal = sum(l["amount_fen"] for l in lines)
    mgmt_rate, tax_rate = D(prices.get("mgmt_rate", "0")), D(prices.get("tax_rate", "0"))
    mgmt = pct(subtotal, mgmt_rate)
    pre_tax = subtotal + mgmt
    tax = pct(pre_tax, tax_rate)
    total = pre_tax + tax
    return {"lines": lines, "subtotal_fen": subtotal, "mgmt_rate": str(mgmt_rate), "mgmt_fen": mgmt,
            "pretax_fen": pre_tax, "tax_rate": str(tax_rate), "tax_fen": tax, "total_fen": total,
            "total_daxie": daxie(total)}


OPTIONAL_ORDER = ["flag", "roadguide", "carpet", "xbanner", "light", "floor", "tea"]


def make_plan(venue: dict, brief: dict, prices: dict | None = None) -> dict:
    """Full agent run, with timings for each step."""
    log = []
    t0 = time.perf_counter()

    def step(name, detail=""):
        log.append({"step": name, "ms": round((time.perf_counter() - t0) * 1000, 1), "detail": detail})

    prices = prices or catalog.load_prices()
    lay = Layout(venue, brief)
    res = lay.run()
    step("布局", f"{len(res['points'])} 个点位，舞台靠{ {'N': '北', 'S': '南', 'E': '东', 'W': '西'}[res['stats']['stage_wall']] }墙")
    chk = checks(venue, res["points"], brief, res["stats"])
    step("净空与规范校验", f"{sum(c['ok'] for c in chk)}/{len(chk)} 项通过")
    lines = bom(res["points"], res["extras"], prices)
    step("物料清单", f"{len(lines)} 类物料")
    q = quote(lines, prices, res["stats"])
    step("报价", f"价税合计 {q['total_fen'] / 100:.2f} 元")
    budget = brief.get("budget_fen")
    advice = []
    if budget and q["total_fen"] > budget:
        over = q["total_fen"] - budget
        advice.append(f"超出预算 {over / 100:.2f} 元。可按下列顺序精简（点“按预算精简”自动执行）：")
        by = {}
        for l in q["lines"]:
            k = next((g["kind"] for g in lines if g["item_no"] == l["item_no"]), None)
            if k in OPTIONAL_ORDER:
                by[k] = by.get(k, 0) + l["amount_fen"]
        for k in OPTIONAL_ORDER:
            if k in by:
                advice.append(f"去掉{catalog.by_kind(prices)[k]['name']}，约省 {by[k] / 100:.0f} 元")
    return {"points": res["points"], "extras": res["extras"], "warnings": res["warnings"], "stats": res["stats"],
            "checks": chk, "bom": lines, "quote": q, "log": log, "budget_advice": advice}


def slim_to_budget(venue, brief, prices=None) -> tuple[dict, list[str]]:
    """Drop optional items one by one (cheapest impact on the event first) until within budget."""
    prices = prices or catalog.load_prices()
    dropped = []
    plan = make_plan(venue, brief, prices)
    budget = brief.get("budget_fen")
    if not budget:
        return plan, dropped
    for kind in OPTIONAL_ORDER:
        if plan["quote"]["total_fen"] <= budget:
            break
        if not any(p["kind"] == kind for p in plan["points"]):
            continue
        dropped.append(catalog.by_kind(prices)[kind]["name"])
        plan["points"] = [p for p in plan["points"] if p["kind"] != kind]
        plan["bom"] = bom(plan["points"], plan["extras"], prices)
        plan["quote"] = quote(plan["bom"], prices, plan["stats"])
    plan["checks"] = checks(venue, plan["points"], brief, plan["stats"])
    plan["budget_advice"] = ([f"已精简：去掉{'、'.join(dropped)}"] if dropped else []) + (
        [f"精简后仍超预算 {(plan['quote']['total_fen'] - budget) / 100:.2f} 元，建议减少舞台面积或背景板尺寸"]
        if plan["quote"]["total_fen"] > budget else ["精简后在预算内"])
    return plan, dropped


def recompute(project: dict, prices: dict | None = None) -> dict:
    """After the designer moves or edits points by hand: re-check, re-list, re-price."""
    prices = prices or catalog.load_prices()
    pts = project["points"]
    seats = sum(p["qty"] for p in pts if p["kind"] == "seats")
    project["stats"]["seats"] = seats
    project["checks"] = checks(project["venue"], pts, project["brief"], project["stats"])
    project["bom"] = bom(pts, project.get("extras", []), prices)
    project["quote"] = quote(project["bom"], prices, project["stats"])
    return project


# ---------------------------------------------------------------- large-model brief reading
def ai_brief(text: str) -> dict:
    """大模型读客户需求：先用规则抽字段，再让大模型补出规则没抓到的（人数、类型、标题、日期、主色、风格、预算、场地、需求）。

    大模型给出的数字（人数、预算）必须能在原话里找到；类型、主色、风格、需求只能取本系统支持的选项；否则丢弃。
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from saig import llm  # noqa: PLC0415

    b = parse_brief(text)
    if not llm.enabled() or not (text or "").strip():
        return b
    data = llm.chat_json([
        {"role": "system", "content": "你是活动布置公司的客户经理，从客户的话里提取活动需求。只提取原话里有的，没有就填 null。输出 JSON："
                                      "{\"guests\": 人数整数, \"type\": \"ceremony开幕式|launch发布会|forum论坛会议|banquet年会晚宴 之一的英文键\", "
                                      "\"title\": \"活动标题\", \"date\": \"X月X日\", \"color_names\": [\"从 科技蓝/中国红/金/绿/紫/橙/青/粉/黑/白 里选\"], "
                                      "\"style\": \"从 科技/国潮/简约/喜庆/商务/清新/复古/极简/未来 里选\", \"budget_yuan\": 预算元整数, "
                                      "\"place\": \"场地名\", \"needs\": [\"从 signin签到/photowall拍照墙/tea茶歇/carpet红毯/flags吊旗/roadguide路引/livestream直播 里选英文键\"], "
                                      "\"no_needs\": [\"客户明确不要的，同上英文键\"], \"summary\": \"一句话复述客户需求，40字内\"}"},
        {"role": "user", "content": text[:1500]}], temperature=0.1, max_tokens=500, order="26", purpose="读需求")
    if not isinstance(data, dict):
        return b
    nums = set(re.findall(r"\d+(?:\.\d+)?", text))
    filled = []
    first = {k: v for k, v in b.items()}
    asked = " ".join(b.get("questions", []))

    def missing(_key, word):
        return word in asked  # 规则没抓到、正在用默认值的字段才让大模型补

    try:
        g = int(data.get("guests") or 0)
    except (TypeError, ValueError):
        g = 0
    if g and missing("guests", "来宾") and str(g) in nums:
        b["guests"] = g
        filled.append("人数")
    if data.get("type") in TYPE_NAME and missing("type", "类型"):
        b["type"] = data["type"]
        filled.append("活动类型")
    t = str(data.get("title") or "").strip()
    if t and missing("title", "标题") and t in text:
        b["title"] = t
        filled.append("标题")
    d = str(data.get("date") or "").strip()
    if d and missing("date", "日期") and all(n in nums for n in re.findall(r"\d+", d)):
        b["date"] = d
        filled.append("日期")
    cn = [c for c in (data.get("color_names") or []) if c in [x[0] for x in COLORS]]
    kw_in = all(any(k in text for k in next(kws for n, _, kws in COLORS if n == c)) for c in cn)
    if cn and kw_in and (missing("colors", "主色") or cn[:2] != (first.get("color_names") or [])[:2]):
        b["colors"] = [next(h for n, h, _ in COLORS if n == c) for c in cn[:2]]
        b["color_names"] = cn[:2]
        filled.append("主色")
    if data.get("style") in STYLES and data["style"] != first.get("style") and data["style"] in text:
        b["style"] = data["style"]
        filled.append("风格")
    try:
        bud = int(float(data.get("budget_yuan") or 0))
    except (TypeError, ValueError):
        bud = 0
    if bud and missing("budget", "预算") and (str(bud) in nums or str(bud // 10000) in nums or str(bud // 1000) in nums):
        b["budget_fen"] = bud * 100
        filled.append("预算")
    p = str(data.get("place") or "").strip()
    if p and not b.get("place") and p in text:
        b["place"] = p
        filled.append("场地")
    extra = [n for n in (data.get("needs") or []) if n in NEEDS]
    nope = [n for n in (data.get("no_needs") or []) if n in NEEDS]
    if extra or nope:
        b["needs"] = sorted((set(b.get("needs") or []) | set(extra)) - set(nope))
        filled.append("需求")
    # re-run defaults/questions on the merged brief: fields still defaulted go back to None so the agent still asks
    for word, label, keys in (("来宾", "人数", ("guests",)), ("类型", "活动类型", ("type",)), ("标题", "标题", ("title",)),
                              ("日期", "日期", ("date",)), ("主色", "主色", ("colors", "color_names")),
                              ("预算", "预算", ("budget_fen",))):
        if word in asked and label not in filled:
            for k in keys:
                b[k] = None
    for k in ("questions", "type_name"):
        b.pop(k, None)
    if "风格" not in filled and not first.get("raw", "").count(first.get("style") or "\0"):
        b["style"] = None
    b = complete_brief(b)
    b["needs"] = sorted(set(b["needs"]) - set(nope))
    b["ai"] = {"model": llm.status()["model"], "filled": filled,
               "summary": str(data.get("summary") or "")[:80]}
    return b
