"""#02 车流统计与机动车、非机动车穿行识别.

Three classes from one local detector (YOLO11s, COCO classes):
  行人 = person ; 机动车 = car / bus / truck ; 非机动车 = bicycle / motorcycle (电动车、摩托在 COCO 里同属 motorcycle)
A person whose box sits on a bicycle/motorcycle is treated as its rider, not a pedestrian.
Zones are judged by the vehicle's ground point (bottom centre), shrunk inward by a margin, so a car
that only touches the edge of a zone is not flagged.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from PIL import Image, ImageDraw  # noqa: E402

from saig import vision  # noqa: E402

CLASS3 = {0: "行人", 2: "机动车", 5: "机动车", 7: "机动车", 1: "非机动车", 3: "非机动车"}
COLORS = {"行人": (34, 197, 94), "机动车": (239, 68, 68), "非机动车": (59, 130, 246)}

DEFAULT_CFG = {
    "conf": 0.35,
    "model": "yolo11m.pt",   # 中大目标准确率 87.3%（COCO val 60 张实测），CPU 约 0.35 秒
    "zones": [],  # [{"name": "步行街主街", "type": "forbidden"|"walk", "pts": [[x,y],...]}]
    # forbidden: 禁行区，机动车与非机动车都提示；walk: 步行区，机动车提示，非机动车只在“高速穿行人群”时提示
    "margin_px": 8,          # ground point must be this far inside the zone
    "m_per_px": 0.02,        # ground-plane scale, for speed (calibrate once per camera)
    "fast_kmh": 15.0,        # non-motor vehicle faster than this ...
    "crowd_radius_m": 4.0,   # ... with at least crowd_min pedestrians within this radius = 高速穿行人群
    "crowd_min": 3,
    "confirm_frames": 2,     # live / sequence: an intrusion must be seen in N consecutive frames
    "count_line": [],        # optional counting line for vehicle flow
    "track_px": 220,
}


def classify(dets: list[dict]) -> list[dict]:
    """Map COCO classes to the 3 classes and mark riders (person on a bicycle / motorcycle)."""
    out = [dict(d, cls3=CLASS3[d["cls"]]) for d in dets if d["cls"] in CLASS3]
    bikes = [d for d in out if d["cls3"] == "非机动车"]
    for p in (d for d in out if d["cls3"] == "行人"):
        px1, py1, px2, py2 = p["box"]
        pcx, pbot = (px1 + px2) / 2, py2
        for b in bikes:
            bx1, by1, bx2, by2 = b["box"]
            # rider: person's horizontal centre over the bike, feet within the bike's height band
            if bx1 <= pcx <= bx2 and by1 - 0.1 * (by2 - by1) <= pbot <= by2 + 0.1 * (by2 - by1):
                p["cls3"] = "骑行者"
                b["ridden"] = True
                break
    return out


def inside_with_margin(pt, poly, margin: float) -> bool:
    if not vision.point_in_poly(pt, poly):
        return False
    # distance to every edge must exceed the margin
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        if _seg_dist(pt, a, b) < margin:
            return False
    return True


def _seg_dist(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy or 1e-9
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def zone_events(objs: list[dict], cfg: dict) -> list[dict]:
    ev = []
    for o in objs:
        if o["cls3"] not in ("机动车", "非机动车"):
            continue
        g = vision.foot(o["box"])
        for z in cfg["zones"]:
            if len(z.get("pts", [])) < 3 or not inside_with_margin(g, z["pts"], float(cfg["margin_px"])):
                continue
            if z.get("type", "forbidden") == "forbidden" or o["cls3"] == "机动车":
                ev.append({"kind": "驶入禁行区" if z.get("type", "forbidden") == "forbidden" else "机动车驶入步行区",
                           "zone": z.get("name", "区域"), "cls3": o["cls3"], "box": o["box"], "conf": o["conf"]})
    return ev


def analyze(img: Image.Image, cfg: dict | None = None) -> dict:
    c = {**DEFAULT_CFG, **(cfg or {})}
    t0 = time.perf_counter()
    dets, _ = vision.detect(img, classes=list(CLASS3), conf=float(c["conf"]), model=c["model"])
    objs = classify(dets)
    events = zone_events(objs, c)
    ms = (time.perf_counter() - t0) * 1000
    counts = {"行人": 0, "机动车": 0, "非机动车": 0, "骑行者": 0}
    for o in objs:
        counts[o["cls3"]] += 1
    return {"counts": counts, "objects": [{k: o[k] for k in ("cls3", "box", "conf")} for o in objs],
            "events": events, "ms": round(ms, 1), "image": render(img, objs, events, c), "size": img.size,
            "note": "只识别车辆和行人类别，不做人脸识别、不识别车牌；提示须人工复核。"}


def render(img, objs, events, cfg) -> str:
    vis = img.convert("RGB").copy()
    d = ImageDraw.Draw(vis, "RGBA")
    f = vision.font(max(14, img.width // 60))
    lw = max(2, img.width // 400)
    for z in cfg["zones"]:
        if len(z.get("pts", [])) >= 3:
            col = (220, 38, 38) if z.get("type", "forbidden") == "forbidden" else (34, 197, 94)
            d.polygon([tuple(p) for p in z["pts"]], fill=col + (40,), outline=col + (255,), width=lw)
            d.text(tuple(z["pts"][0]), z.get("name", ""), fill=col, font=f)
    hit = {tuple(e["box"]) for e in events}
    for o in objs:
        col = COLORS.get(o["cls3"], (156, 163, 175))
        w = lw * 2 if tuple(o["box"]) in hit else lw
        d.rectangle(o["box"], outline=(255, 0, 0) if tuple(o["box"]) in hit else col, width=w)
        if o["cls3"] != "骑行者":
            d.text((o["box"][0] + 2, o["box"][1] - f.size - 2), o["cls3"], fill=col, font=f)
        if o["cls3"] in ("机动车", "非机动车"):
            gx, gy = vision.foot(o["box"])
            d.ellipse([gx - 4, gy - 4, gx + 4, gy + 4], fill=col)
    if len(cfg.get("count_line") or []) == 2:
        d.line([tuple(p) for p in cfg["count_line"]], fill=(245, 158, 11), width=lw * 2)
    return vision.to_data_url(vis)


class SequenceState:
    """Per-camera state across frames: tracking, flow counts, speed and confirmed events."""

    def __init__(self, cfg: dict):
        self.cfg = {**DEFAULT_CFG, **cfg}
        # one tracker per class so a pedestrian can never inherit a bicycle's track (and its speed)
        self.trackers = {k: vision.CentroidTracker(max_dist=float(self.cfg.get("track_px", 140)))
                         for k in ("机动车", "非机动车", "行人")}
        self.fast_streak: dict = {}
        self.fast_alarmed: set = set()  # one alarm per track
        self.seen_t: dict = {}  # track id -> time it was last observed (speed over gaps uses the real interval)
        self.flow = {k: vision.LineCounter(self.cfg["count_line"]) for k in ("机动车", "非机动车", "行人")} \
            if len(self.cfg.get("count_line") or []) == 2 else None
        self.streak: dict[tuple, int] = {}
        self.last_t: float | None = None
        self.prev_pts: dict[int, tuple] = {}
        self.cls_of: dict[int, str] = {}
        self.seen_ids: dict[str, set] = {"机动车": set(), "非机动车": set(), "行人": set()}

    def step(self, img: Image.Image, t_sec: float) -> dict:
        r = analyze(img, self.cfg)
        objs = r["objects"]
        movers = [o for o in objs if o["cls3"] in ("机动车", "非机动车", "行人")]
        pts = [vision.foot(o["box"]) for o in movers]
        tracked = []
        for k, trk in self.trackers.items():
            sub = [p for p, o in zip(pts, movers) if o["cls3"] == k]
            tracked += [((k, tid), cur, prev) for tid, cur, prev in trk.update(sub)]
        self.last_t = t_sec
        fast = []
        peds = [vision.foot(o["box"]) for o in objs if o["cls3"] == "行人"]
        for tid, cur, prev in tracked:
            o = movers[pts.index(cur)]
            self.seen_ids[o["cls3"]].add(tid)
            dt = t_sec - self.seen_t[tid] if tid in self.seen_t else None
            self.seen_t[tid] = t_sec
            if o["cls3"] == "非机动车" and prev is not None and dt and dt > 0:
                kmh = math.dist(cur, prev) * float(self.cfg["m_per_px"]) / dt * 3.6
                near = sum(1 for p in peds if math.dist(p, cur) * float(self.cfg["m_per_px"]) <= float(self.cfg["crowd_radius_m"]))
                o["kmh"] = round(kmh, 1)
                # speed must be sustained over two consecutive steps of the same track (rejects ID swaps / box jitter)
                self.fast_streak[tid] = self.fast_streak.get(tid, 0) + 1 if kmh >= float(self.cfg["fast_kmh"]) else 0
                if self.fast_streak[tid] >= 2 and tid not in self.fast_alarmed and near >= int(self.cfg["crowd_min"]):
                    self.fast_alarmed.add(tid)
                    fast.append({"kind": "非机动车高速穿行人群", "zone": "", "cls3": "非机动车", "box": o["box"],
                                 "kmh": round(kmh, 1), "nearby_people": near})
        if self.flow:
            for k, lc in self.flow.items():
                lc.update([(tid, cur, prev) for tid, cur, prev in tracked if tid[0] == k])
        # confirmation over consecutive frames (zone intrusions)
        confirmed = []
        keys_now = set()
        for e in r["events"]:
            g = vision.foot(e["box"])
            # key by track id so a vehicle that keeps moving inside the zone keeps its streak
            tid = next((t for t, cur, _p in tracked if t[0] == e["cls3"] and math.dist(cur, g) < 1e-6), None)
            key = (e["kind"], e["zone"], tid) if tid else (e["kind"], e["zone"], round(g[0] / 60), round(g[1] / 60))
            keys_now.add(key)
            self.streak[key] = self.streak.get(key, 0) + 1
            if self.streak[key] == int(self.cfg["confirm_frames"]):
                confirmed.append(e)
        for k in list(self.streak):
            if k not in keys_now:
                del self.streak[k]
        r["confirmed_events"] = confirmed + fast
        r["flow"] = {k: {"in": lc.entered, "out": lc.left} for k, lc in self.flow.items()} if self.flow else None
        r["unique"] = {k: len(v) for k, v in self.seen_ids.items()}
        return r
