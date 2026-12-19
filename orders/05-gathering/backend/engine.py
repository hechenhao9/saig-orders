"""#05 异常聚集识别：人数突增 + 围聚（停留聚集），支持白名单区域和白名单时段.

Pipeline for one still (camera grabs one frame every few seconds):
  1. person detection (YOLO11s, COCO class 0 only; no face / identity anywhere)
  2. ground projection: foot points -> metres on the ground plane. The camera is calibrated
     automatically from the people themselves: apparent body height h grows linearly with the
     foot row y, h = b * (y - y_h). Fitting b and y_h gives the horizon row y_h and the camera
     height (1.7 m / b), so X = (x - cx) * 1.7 / h(y), Z = f * 1.7 / h(y). Fallback: each person's own
     box height (or a fixed m/px from the UI).
  3. people inside a whitelist zone are left out of every rule (they are still drawn, in grey)
  4. 围聚 = DBSCAN on the ground points (eps metres, core >= core_k) -> clusters of >= min_people;
     each cluster is tracked frame to frame by its centre; dwell = time the cluster stayed within
     drift_m of where it formed. Alarm when dwell >= dwell_s. Moving groups never accumulate dwell.
  5. 人数突增 = for the whole frame (or each watch zone): mean of the last recent_s seconds vs the
     median of the base_s seconds before that; alarm when rise >= surge_add, ratio >= surge_ratio and
     the least-squares slope over slope_s >= slope_min people/min, for confirm consecutive stills.
  6. whitelist time periods (weekday + HH:MM, overnight ok, 节假日 / 调休上班日 calendar): rules keep
     running but alarms are suppressed; a gathering has to stay dwell_s *after* the period ends.
  7. event merging: one alert per event; a surge stays one event until the count falls back, then
     a cooldown; a gathering that splits / re-forms near an alerted one within cooldown_s is merged.
"""
from __future__ import annotations

import math
import statistics
import sys
import time
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from PIL import Image, ImageDraw  # noqa: E402

from saig import vision  # noqa: E402

PERSON_H = 1.7  # metres, average standing adult (only used to scale the ground plane)

DEFAULT_CFG = {
    "conf": 0.30,
    "model": "yolo11s.pt",
    # zones: {"name", "type": "white" (白名单区，区域内的人不参与判断) | "watch" (监测区，单独统计突增), "pts"}
    "zones": [],
    # whitelist time periods: {"name", "days": [1..7, 8], "start": "HH:MM", "end": "HH:MM"}; 8 = 节假日
    "periods": [],
    "holidays": [],          # ["2027-01-01", "2027-02-16~2027-02-22"] or {"date": ..., "name": ...}
    "workdays": [],          # 调休上班日：按工作日（周一）规则判断
    "scale_mode": "auto",    # auto（按人体高度自动标定地面）| fixed（固定 米/像素）
    "m_per_px": 0.02,
    "hfov_deg": 60.0,        # assumed horizontal field of view, for the depth axis
    # 围聚
    "eps_m": 1.8,            # neighbours within this ground distance belong together
    "core_k": 3,             # DBSCAN core point: itself + >= 2 neighbours
    "min_people": 6,
    "dwell_s": 90,           # must stay at least this long
    "drift_m": 3.0,          # centre may drift this far from where it formed and still count as staying
    "match_m": 3.0,          # cluster centre matching between stills
    "gap_s": 25,             # tolerate a cluster missing / under-size for this long (occlusion, missed boxes)
    # 人数突增
    "recent_s": 60,
    "base_s": 600,
    "slope_s": 120,
    "surge_add": 6,          # recent mean - baseline median >= this many people
    "surge_ratio": 1.5,      # and recent >= ratio * baseline
    "slope_min": 5.0,        # and rising at >= this many people per minute
    "confirm": 1,            # consecutive stills (the 60 s mean already smooths single-frame noise)
    # 事件合并
    "cooldown_s": 300,
    "merge_m": 5.0,
}

RULE_TEXT = {
    "围聚": "同一地点 {n} 人聚在 {eps} 米内、停留 {dwell} 秒 ≥ 阈值 {th} 秒",
    "人数突增": "近 {rs} 秒平均 {rec} 人，比前 {bs} 秒基线 {base} 人多 {rise} 人（≥{add}），上升 {slope} 人/分（≥{smin}）",
}


# ---------------------------------------------------------------- time whitelist
def _parse_day(s: str) -> date:
    return datetime.strptime(s.strip()[:10], "%Y-%m-%d").date()


def _date_items(items) -> list[tuple[date, date, str]]:
    out = []
    for it in items or []:
        if isinstance(it, dict):
            s, name = str(it.get("date", "")), it.get("name", "节假日")
        else:
            parts = str(it).split(maxsplit=1)
            s, name = (parts[0] if parts else ""), (parts[1] if len(parts) > 1 else "节假日")
        if not s:
            continue
        try:
            a, b = (s.split("~", 1) if "~" in s else (s, s))
            out.append((_parse_day(a), _parse_day(b), name))
        except ValueError:
            continue
    return out


def _hm(s: str) -> int:
    h, m = str(s).split(":")[:2]
    return int(h) * 60 + int(m)


def day_kind(d: date, cfg: dict) -> tuple[int, str | None]:
    """Return (day code 1..7 or 8 for a holiday, holiday name)."""
    for a, b, _n in _date_items(cfg.get("workdays")):
        if a <= d <= b:
            return 1, None  # 调休上班日：按工作日处理
    for a, b, n in _date_items(cfg.get("holidays")):
        if a <= d <= b:
            return 8, n
    return d.isoweekday(), None


def time_whitelist(ts: float, cfg: dict) -> str | None:
    """Name of the whitelist period active at ts (local time), or None. End time is exclusive."""
    dt = datetime.fromtimestamp(ts)
    today, hol = day_kind(dt.date(), cfg)
    yday, _ = day_kind(dt.date() - timedelta(days=1), cfg)
    m = dt.hour * 60 + dt.minute + dt.second / 60
    for p in cfg.get("periods") or []:
        try:
            s, e = _hm(p.get("start", "00:00")), _hm(p.get("end", "24:00"))
        except (ValueError, AttributeError):
            continue
        days = {int(x) for x in p.get("days") or []}
        name = p.get("name") or "白名单时段"
        if s < e:
            hit = today in days and s <= m < e
        elif s > e:  # crosses midnight: belongs to the day it starts on
            hit = (today in days and m >= s) or (yday in days and m < e)
        else:
            hit = today in days
        if hit:
            return f"{name}（{p.get('start')}–{p.get('end')}{'，' + hol if hol and today == 8 else ''}）"
    return None


# ---------------------------------------------------------------- ground plane
class Ground:
    """Foot point (px) -> ground (X, Z) metres from people's apparent heights."""

    def __init__(self, cfg: dict, size: tuple[int, int]):
        self.cfg, self.W, self.H = cfg, size[0], size[1]
        self.f = self.W / 2 / math.tan(math.radians(float(cfg.get("hfov_deg", 60))) / 2)
        self.b = self.yh = None

    def fit(self, samples: list[tuple[float, float]]) -> bool:
        """samples: (foot y, box height). Robust least squares h = b*y + a; horizon y_h = -a/b."""
        pts = list(samples)
        if len(pts) < 6 or max(p[0] for p in pts) - min(p[0] for p in pts) < 0.12 * self.H:
            return False
        # robust start: median of pairwise slopes (Theil-Sen on an even subsample), then trimmed least squares
        sub = sorted(pts)[:: max(1, len(pts) // 60)]
        slopes = [(q[1] - p[1]) / (q[0] - p[0]) for k, p in enumerate(sub) for q in sub[k + 1:] if q[0] - p[0] > 15]
        if not slopes:
            return False
        b = statistics.median(slopes)
        a = statistics.median(p[1] - b * p[0] for p in pts)
        for _ in range(4):
            res = [abs(p[1] - (a + b * p[0])) for p in pts]
            mad = max(2.0, statistics.median(res))
            keep = [p for p, r in zip(pts, res) if r <= 2.5 * mad]
            if len(keep) < 6:
                return False
            n = len(keep)
            my, mh = sum(p[0] for p in keep) / n, sum(p[1] for p in keep) / n
            sxx = sum((p[0] - my) ** 2 for p in keep)
            if sxx <= 0:
                return False
            b = sum((p[0] - my) * (p[1] - mh) for p in keep) / sxx
            a = mh - b * my
        pts = keep
        if b <= 0.02:
            return False
        yh = -a / b
        if yh >= min(p[0] for p in pts) - 20 or yh < -3 * self.H:
            return False
        self.b, self.yh = b, yh
        return True

    @property
    def ok(self) -> bool:
        return self.b is not None

    def h_at(self, y: float) -> float:
        return max(8.0, self.b * (y - self.yh))

    def to_ground(self, foot, box_h: float | None = None) -> tuple[float, float]:
        x, y = foot
        if self.cfg.get("scale_mode") == "fixed":
            m = float(self.cfg.get("m_per_px", 0.02))
            return (x * m, y * m)
        h = self.h_at(y) if self.ok else max(8.0, box_h or 100.0)
        s = PERSON_H / h
        return ((x - self.W / 2) * s, self.f * s)

    def describe(self) -> str:
        if self.cfg.get("scale_mode") == "fixed":
            return f"固定比例尺 {self.cfg.get('m_per_px')} 米/像素"
        if not self.ok:
            return "按每个人自身身高估算距离（人数不足，尚未自动标定）"
        return f"已按人体高度自动标定：地平线 y≈{self.yh:.0f}，相机高约 {PERSON_H / self.b:.1f} 米"


def isolated_samples(persons: list[dict]) -> list[tuple[float, float]]:
    """(foot y, height) of people whose box overlaps nobody (heights of occluded people are unreliable)."""
    out = []
    for i, p in enumerate(persons):
        x1, y1, x2, y2 = p["box"]
        if any(not (x2 < q["box"][0] or q["box"][2] < x1 or y2 < q["box"][1] or q["box"][3] < y1)
               for j, q in enumerate(persons) if j != i):
            continue
        if y1 <= 2:  # cut by the top edge
            continue
        out.append((y2, y2 - y1))
    return out


# ---------------------------------------------------------------- clustering
def dbscan(pts: list[tuple[float, float]], eps: float, core_k: int) -> list[list[int]]:
    """Plain DBSCAN (core point = itself + >= core_k-1 neighbours within eps). Returns clusters of indices."""
    n = len(pts)
    nb = [[j for j in range(n) if math.dist(pts[i], pts[j]) <= eps] for i in range(n)]
    core = [len(v) >= core_k for v in nb]
    label = [-1] * n
    clusters = []
    for i in range(n):
        if label[i] != -1 or not core[i]:
            continue
        cid = len(clusters)
        members, stack = [], [i]
        label[i] = cid
        while stack:
            k = stack.pop()
            members.append(k)
            if not core[k]:
                continue
            for j in nb[k]:
                if label[j] == -1:
                    label[j] = cid
                    stack.append(j)
        clusters.append(sorted(members))
    return clusters


def ls_slope(series: list[tuple[float, float]]) -> float:
    """Least-squares slope in units per minute."""
    if len(series) < 2:
        return 0.0
    mt = sum(t for t, _ in series) / len(series)
    mv = sum(v for _, v in series) / len(series)
    sxx = sum((t - mt) ** 2 for t, _ in series)
    if sxx <= 0:
        return 0.0
    return sum((t - mt) * (v - mv) for t, v in series) / sxx * 60


def fmt_dur(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}分{s % 60:02d}秒" if s >= 60 else f"{s}秒"


# ---------------------------------------------------------------- per-camera state
class GatherState:
    """One camera across stills. step(img, ts) or step_dets(persons, ts, size) for tests."""

    def __init__(self, cfg: dict | None = None):
        self.cfg = {**DEFAULT_CFG, **(cfg or {})}
        self.samples: deque = deque(maxlen=400)  # (foot y, h) for calibration
        self.ground: Ground | None = None
        self.size = None
        self.tracks: dict[int, dict] = {}
        self.next_tid = 1
        self.events: list[dict] = []     # gathering events (merged)
        self.series: dict[str, deque] = {}
        self.surge: dict[str, dict] = {}
        self.t_first: float | None = None
        self.next_eid = 1

    # ---- helpers
    def areas(self) -> list[dict]:
        w = [z for z in self.cfg["zones"] if z.get("type") == "watch" and len(z.get("pts", [])) >= 3]
        return w or [{"name": "全画面", "pts": []}]

    def _calibrate(self, persons, size):
        if self.ground is None or self.size != size:
            self.ground = Ground(self.cfg, size)
            self.size = size
        self.samples.extend(isolated_samples(persons))
        self.ground.fit(list(self.samples))

    # ---- main entry points
    def step(self, img: Image.Image, ts: float) -> dict:
        t0 = time.perf_counter()
        dets, _ = vision.detect(img, classes=[0], conf=float(self.cfg["conf"]), model=self.cfg["model"])
        det_ms = (time.perf_counter() - t0) * 1000
        r = self.step_dets([{"box": d["box"], "conf": d["conf"]} for d in dets], ts, img.size)
        r["image"] = render(img, r, self.cfg)
        r["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        r["det_ms"] = round(det_ms, 1)
        return r

    def foot(self, p: dict, persons: list[dict], k: int) -> tuple[float, float]:
        """Ground contact point. If the lower body is hidden behind a nearer person (box bottom inside
        another box that reaches lower) and the box is too short for its row, project from the head top."""
        x1, y1, x2, y2 = p["box"]
        g = self.ground
        if g is None or not g.ok or self.cfg.get("scale_mode") == "fixed":
            return vision.foot(p["box"])
        def covers(q):  # q is nearer (reaches lower) and its top edge is at / above p's cut-off bottom
            ox = min(x2, q["box"][2]) - max(x1, q["box"][0])
            return ox > 0.3 * (x2 - x1) and q["box"][1] - 15 <= y2 < q["box"][3] - 4
        occluded = any(j != k and covers(q) for j, q in enumerate(persons))
        if occluded and y2 - y1 < 0.85 * g.h_at(y2) and g.b < 0.95:
            y_est = (y1 - g.b * g.yh) / (1 - g.b)
            if y_est > y2:
                return ((x1 + x2) / 2, min(y_est, float(self.size[1])))
        return vision.foot(p["box"])

    def step_dets(self, persons: list[dict], ts: float, size=(1280, 720)) -> dict:
        c = self.cfg
        if self.t_first is None:
            self.t_first = ts
        self._calibrate(persons, size)
        white_zones = [z for z in c["zones"] if z.get("type") == "white" and len(z.get("pts", [])) >= 3]
        people = []
        for k, p in enumerate(persons):
            f = self.foot(p, persons, k)
            wz = next((z.get("name", "白名单区") for z in white_zones if vision.point_in_poly(f, z["pts"])), None)
            g = self.ground.to_ground(f, p["box"][3] - p["box"][1])
            people.append({"box": [round(v, 1) for v in p["box"]], "conf": p.get("conf", 1.0),
                           "foot": [round(f[0], 1), round(f[1], 1)], "g": [round(g[0], 2), round(g[1], 2)],
                           "white": wz})
        active = [i for i, p in enumerate(people) if not p["white"]]
        tw = time_whitelist(ts, c)

        # -------- 围聚
        cl_idx = dbscan([tuple(people[i]["g"]) for i in active], float(c["eps_m"]), int(c["core_k"]))
        clusters = []
        for members in cl_idx:
            idx = [active[k] for k in members]
            gx = sum(people[i]["g"][0] for i in idx) / len(idx)
            gz = sum(people[i]["g"][1] for i in idx) / len(idx)
            fx = [people[i]["foot"][0] for i in idx]
            fy = [people[i]["foot"][1] for i in idx]
            clusters.append({"members": idx, "n": len(idx), "g": (gx, gz),
                             "center_px": [round(sum(fx) / len(fx), 1), round(sum(fy) / len(fy), 1)],
                             "bbox_px": [min(people[i]["box"][0] for i in idx), min(fy) - 10,
                                         max(people[i]["box"][2] for i in idx), max(fy) + 10],
                             "radius_m": round(max(math.dist(people[i]["g"], (gx, gz)) for i in idx), 1)})
        big = [cl for cl in clusters if cl["n"] >= int(c["min_people"])]
        fired, suppressed = [], []
        pairs = sorted((math.dist(tr["last"], cl["g"]), tid, k) for tid, tr in self.tracks.items()
                       for k, cl in enumerate(big) if math.dist(tr["last"], cl["g"]) <= float(c["match_m"]))
        used_t, used_c = set(), set()
        for _d, tid, k in pairs:
            if tid in used_t or k in used_c:
                continue
            used_t.add(tid)
            used_c.add(k)
            big[k]["tid"] = tid
        # a tracked gathering that came out under-size or split this still (occlusion, missed boxes):
        # recount the people round its last centre; enough -> still the same gathering, some -> keep it alive
        taken = {i for cl in big for i in cl["members"]}
        for tid, tr in self.tracks.items():
            if tid in used_t:
                continue
            near = [i for i in active if i not in taken
                    and math.dist(people[i]["g"], tr["last"]) <= min(3.5, tr.get("r", 2.0) + float(c["eps_m"]) / 2)]
            if len(near) >= int(c["min_people"]):
                gx = sum(people[i]["g"][0] for i in near) / len(near)
                gz = sum(people[i]["g"][1] for i in near) / len(near)
                fy = [people[i]["foot"][1] for i in near]
                cl = {"members": near, "n": len(near), "g": (gx, gz), "tid": tid,
                      "center_px": [round(sum(people[i]["foot"][0] for i in near) / len(near), 1), round(sum(fy) / len(fy), 1)],
                      "bbox_px": [min(people[i]["box"][0] for i in near), min(fy) - 10, max(people[i]["box"][2] for i in near), max(fy) + 10],
                      "radius_m": round(max(math.dist(people[i]["g"], (gx, gz)) for i in near), 1)}
                clusters = [x for x in clusters if not set(x["members"]) & set(near)] + [cl]
                big.append(cl)
                used_t.add(tid)
                used_c.add(len(big) - 1)
                taken |= set(near)
            elif len(near) >= 3:
                tr["seen"] = ts
        for k, cl in enumerate(big):
            if k in used_c:
                continue
            tid = self.next_tid
            self.next_tid += 1
            self.tracks[tid] = {"anchor": cl["g"], "last": cl["g"], "t0": ts, "t0_raw": ts, "seen": ts,
                                "event": None, "hist": [], "suppressed": False}
            cl["tid"] = tid
        for tid in list(self.tracks):
            if tid not in {cl["tid"] for cl in big} and ts - self.tracks[tid]["seen"] > float(c["gap_s"]):
                del self.tracks[tid]
        for cl in big:
            tr = self.tracks[cl["tid"]]
            if math.dist(tr["anchor"], cl["g"]) > float(c["drift_m"]):  # it is moving: start again here
                tr.update(anchor=cl["g"], t0=ts, t0_raw=ts, hist=[])
            tr["last"], tr["seen"], tr["r"] = cl["g"], ts, cl["radius_m"]
            tr["hist"].append([ts, cl["n"]])
            if tw:
                tr["t0"] = ts  # dwell only counts outside whitelist periods
            dwell, dwell_raw = ts - tr["t0"], ts - tr["t0_raw"]
            cl["dwell_s"] = round(dwell, 1)
            cl["status"] = "提示中" if tr["event"] else ("待确认" if not tw else "白名单时段")
            if tr["event"] is not None:
                ev = self.events[tr["event"]]
                ev.update(t_last=ts, n_peak=max(ev["n_peak"], cl["n"]), dwell_s=round(ts - ev["t_start"], 1),
                          g=cl["g"])
                continue
            if tw and dwell_raw >= float(c["dwell_s"]) and not tr["suppressed"]:
                tr["suppressed"] = True
                suppressed.append({"kind": "围聚", "reason": f"白名单时段：{tw}", "n": cl["n"],
                                   "dwell_s": round(dwell_raw), "center_px": cl["center_px"]})
            if not tw and dwell >= float(c["dwell_s"]):
                merged = next((j for j, ev in enumerate(self.events)
                               if math.dist(ev["g"], cl["g"]) <= float(c["merge_m"])
                               and ts - ev["t_last"] <= float(c["cooldown_s"])), None)
                if merged is not None:
                    tr["event"] = merged
                    cl["status"] = "提示中（已合并）"
                    self.events[merged]["merged"] += 1
                    self.events[merged]["t_last"] = ts
                    continue
                self.events.append({"t_start": tr["t0"], "t_last": ts, "g": cl["g"], "n_peak": cl["n"],
                                    "dwell_s": round(dwell, 1), "merged": 0})
                tr["event"] = len(self.events) - 1
                cl["status"] = "提示中"
                fired.append({"kind": "围聚", "n": cl["n"], "dwell_s": round(dwell), "center_px": cl["center_px"],
                              "bbox_px": cl["bbox_px"], "radius_m": cl["radius_m"], "eid": self._eid(),
                              "cluster_curve": [[round(t - ts), n] for t, n in tr["hist"]][-60:],
                              "rule": RULE_TEXT["围聚"].format(n=cl["n"], eps=c["eps_m"], dwell=round(dwell),
                                                               th=c["dwell_s"])})
        for cl in clusters:
            cl.setdefault("status", "人数不足")
            cl.setdefault("dwell_s", 0)
            cl.pop("g", None)

        # -------- 人数突增
        surge_rows = []
        for a in self.areas():
            name = a["name"]
            cnt = sum(1 for i in active if vision.point_in_poly(people[i]["foot"], a["pts"]))
            s = self.series.setdefault(name, deque(maxlen=2000))
            s.append((ts, cnt))
            while s and s[0][0] < ts - float(c["base_s"]) - float(c["recent_s"]) - 1200:
                s.popleft()
            st = self.surge.setdefault(name, {"streak": 0, "active": False, "until": -1e18, "suppressed": False})
            rs, bs = float(c["recent_s"]), float(c["base_s"])
            recent = [v for t, v in s if t > ts - rs]
            base = [v for t, v in s if ts - rs - bs < t <= ts - rs]
            row = {"area": name, "count": cnt, "recent": None, "base": None, "rise": None, "slope": None,
                   "state": "积累基线中"}
            if len(recent) >= 2 and len(base) >= 3:
                rec, bas = sum(recent) / len(recent), statistics.median(base)
                slope = ls_slope([(t, v) for t, v in s if t > ts - float(c["slope_s"])])
                rise = rec - bas
                cond = rise >= float(c["surge_add"]) and rec >= float(c["surge_ratio"]) * bas and slope >= float(c["slope_min"])
                st["streak"] = st["streak"] + 1 if cond else 0
                row.update(recent=round(rec, 1), base=round(bas, 1), rise=round(rise, 1), slope=round(slope, 1),
                           threshold=round(max(bas + float(c["surge_add"]), float(c["surge_ratio"]) * bas), 1))
                if st["active"] and rise < float(c["surge_add"]) / 2:
                    st.update(active=False, until=ts + float(c["cooldown_s"]))
                if st["suppressed"] and rise < float(c["surge_add"]) / 2:
                    st["suppressed"] = False
                if st["streak"] >= int(c["confirm"]) and not st["active"] and not st["suppressed"]:
                    info = {"kind": "人数突增", "area": name, "n": cnt, "recent": round(rec, 1), "base": round(bas, 1),
                            "rise": round(rise, 1), "slope": round(slope, 1),
                            "rule": RULE_TEXT["人数突增"].format(rs=int(rs), rec=round(rec, 1), bs=int(bs),
                                                               base=round(bas, 1), rise=round(rise, 1),
                                                               add=c["surge_add"], slope=round(slope, 1),
                                                               smin=c["slope_min"])}
                    if tw:
                        st["suppressed"] = True
                        suppressed.append({**info, "reason": f"白名单时段：{tw}"})
                    elif ts < st["until"]:
                        row["state"] = "冷却中"
                    else:
                        st["active"] = True
                        info["eid"] = self._eid()
                        fired.append(info)
                row["state"] = ("突增提示中" if st["active"] else "白名单时段" if st["suppressed"] else
                                ("冷却中" if ts < st["until"] else ("疑似上升" if st["streak"] else "正常")))
            surge_rows.append(row)
        for e in fired:
            e["curve"] = self.curve(ts, e.get("area") or self.areas()[0]["name"])
            e["baseline"] = next((r["base"] for r in surge_rows if r["area"] == e.get("area", surge_rows[0]["area"])), None)
        n_white = sum(1 for p in people if p["white"])
        return {"t": ts, "persons": people, "clusters": clusters, "surge": surge_rows, "events": fired,
                "suppressed": suppressed, "time_whitelist": tw,
                "counts": {"total": len(people), "counted": len(people) - n_white, "whitelisted": n_white,
                           "clusters": len(big), "max_cluster": max([cl["n"] for cl in clusters], default=0)},
                "ground": self.ground.describe(), "size": list(size),
                "note": "只检测“人”这一类目标并计数，不做人脸识别、不输出身份；提示须人工复核。"}

    def _eid(self) -> int:
        self.next_eid += 1
        return self.next_eid - 1

    def curve(self, ts: float, area: str, span_s: float = 900) -> list[list]:
        """Head count of one area over the last span_s seconds, x = seconds relative to now (<= 0)."""
        return [[round(t - ts), v] for t, v in self.series.get(area, []) if t >= ts - span_s]


# ---------------------------------------------------------------- drawing
def _ellipse(d: ImageDraw.ImageDraw, bbox, col, width):
    x1, y1, x2, y2 = bbox
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    rx, ry = (x2 - x1) / 2 + 18, max(30, (y2 - y1) / 2 + 22)
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=col, width=width)


def _dashed_poly(d, pts, col, width, dash=14):
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        L = math.hypot(x2 - x1, y2 - y1)
        n = max(1, int(L / dash))
        for k in range(0, n, 2):
            a, b = k / n, min(1, (k + 1) / n)
            d.line([x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b], fill=col, width=width)


def render_pil(img: Image.Image, r: dict, cfg: dict) -> Image.Image:
    vis = img.convert("RGB").copy()
    d = ImageDraw.Draw(vis, "RGBA")
    W = img.width
    f = vision.font(max(15, W // 58))
    fs = vision.font(max(13, W // 80))
    lw = max(2, W // 450)
    for z in cfg.get("zones", []):
        if len(z.get("pts", [])) < 3:
            continue
        pts = [tuple(p) for p in z["pts"]]
        if z.get("type") == "white":
            d.polygon(pts, fill=(245, 158, 11, 46))
            _dashed_poly(d, pts, (245, 158, 11, 255), lw + 1)
            top = min(pts, key=lambda q: q[1])
            lab = "白名单区·" + z.get("name", "")
            d.rectangle([top[0], top[1] - fs.size - 8, top[0] + d.textlength(lab, font=fs) + 10, top[1] - 2], fill=(245, 158, 11, 230))
            d.text((top[0] + 5, top[1] - fs.size - 6), lab, fill=(60, 30, 0), font=fs)
        else:
            d.polygon(pts, outline=(59, 130, 246, 255), width=lw)
            d.text((pts[0][0] + 6, pts[0][1] + 4), "监测区·" + z.get("name", ""), fill=(37, 99, 235), font=fs)
    in_cluster = {i for cl in r["clusters"] if cl["n"] >= int(cfg["min_people"]) for i in cl["members"]}
    for i, p in enumerate(r["persons"]):
        col = (156, 163, 175) if p["white"] else ((239, 68, 68) if i in in_cluster else (34, 197, 94))
        d.rectangle(p["box"], outline=col + (230,), width=lw)
        fx, fy = p["foot"]
        d.ellipse([fx - 3, fy - 3, fx + 3, fy + 3], fill=col)
    for cl in r["clusters"]:
        if cl["n"] < int(cfg["min_people"]):
            continue
        alarm = cl["status"].startswith("提示中")
        col = (220, 38, 38) if alarm else (249, 115, 22)
        _ellipse(d, cl["bbox_px"], col, lw * (3 if alarm else 2))
        txt = f"{'围聚' if alarm else '聚集'} {cl['n']}人 · 停留{fmt_dur(cl['dwell_s'])}"
        if cl["status"] == "白名单时段":
            txt += "（白名单时段）"
        tx, ty = cl["bbox_px"][0], max(0, cl["bbox_px"][1] - 2.2 * f.size - 30)
        tw_ = d.textlength(txt, font=f)
        d.rectangle([tx - 4, ty - 2, tx + tw_ + 6, ty + f.size + 6], fill=col + (225,))
        d.text((tx, ty), txt, fill=(255, 255, 255), font=f)
    # head-up line: counts, surge state, time whitelist
    s0 = r["surge"][0] if r["surge"] else None
    line = f"计入 {r['counts']['counted']} 人"
    if r["counts"]["whitelisted"]:
        line += f" · 白名单区 {r['counts']['whitelisted']} 人"
    if s0 and s0.get("base") is not None:
        line += f" · 近1分钟 {s0['recent']} / 基线 {s0['base']}"
    if any(e["kind"] == "人数突增" for e in r["events"]) or any(s["state"] == "突增提示中" for s in r["surge"]):
        line += " · 人数突增"
    hw = d.textlength(line, font=f)
    d.rectangle([8, 8, 20 + hw, 16 + f.size + 6], fill=(17, 24, 39, 200))
    d.text((14, 10), line, fill=(255, 255, 255), font=f)
    if r.get("time_whitelist"):
        t2 = "白名单时段：" + r["time_whitelist"] + " · 提示已抑制"
        w2 = d.textlength(t2, font=fs)
        d.rectangle([8, 22 + f.size + 6, 20 + w2, 30 + f.size + 6 + fs.size + 4], fill=(245, 158, 11, 220))
        d.text((14, 26 + f.size + 6), t2, fill=(40, 20, 0), font=fs)
    return vis


def render(img: Image.Image, r: dict, cfg: dict) -> str:
    return vision.to_data_url(render_pil(img, r, cfg))


def evidence_card(frame: Image.Image, event: dict, camera: str, ts: float, demo: bool) -> Image.Image:
    """Evidence image: annotated still + head-count curve + which rule fired (for printing / export)."""
    W = frame.width
    ph = 300
    card = Image.new("RGB", (W, frame.height + ph), (255, 255, 255))
    card.paste(frame, (0, 0))
    d = ImageDraw.Draw(card)
    f, fs = vision.font(22), vision.font(16)
    y0 = frame.height
    d.rectangle([0, y0, W, y0 + 44], fill=(17, 24, 39))
    title = f"{event['kind']}提示 · {camera} · {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))}"
    d.text((14, y0 + 10), title, fill=(255, 255, 255), font=f)
    tag = "辅助提示 · 待人工复核" + (" · 演示（合成示意）" if demo else "")
    d.text((W - d.textlength(tag, font=fs) - 14, y0 + 14), tag, fill=(253, 186, 116), font=fs)
    d.text((14, y0 + 54), "触发规则：" + event["rule"], fill=(31, 41, 55), font=fs)
    # chart
    cx0, cy0, cx1, cy1 = 60, y0 + 92, W - 30, y0 + ph - 34
    d.rectangle([cx0, cy0, cx1, cy1], outline=(229, 231, 235))
    curve = event.get("curve") or []
    series = [("画面人数", (37, 99, 235), curve)]
    if event.get("cluster_curve"):
        series.append(("聚集团人数", (220, 38, 38), event["cluster_curve"]))
    xs = [p[0] for _n, _c, s in series for p in s] or [0]
    ys = [p[1] for _n, _c, s in series for p in s] or [1]
    xa, xb = min(xs + [-60]), 0
    yb = max(ys + [event.get("baseline") or 0]) * 1.15 + 1
    X = lambda x: cx0 + (x - xa) / max(1, xb - xa) * (cx1 - cx0)  # noqa: E731
    Y = lambda y: cy1 - y / yb * (cy1 - cy0)  # noqa: E731
    for k in range(5):
        v = yb * k / 4
        d.line([cx0, Y(v), cx1, Y(v)], fill=(243, 244, 246))
        d.text((10, Y(v) - 9), f"{v:.0f}", fill=(107, 114, 128), font=fs)
    if event.get("baseline") is not None:
        yv = Y(event["baseline"])
        for xx in range(int(cx0), int(cx1), 12):
            d.line([xx, yv, xx + 6, yv], fill=(107, 114, 128), width=1)
        d.text((cx0 + 6, yv - 20), f"基线 {event['baseline']}", fill=(107, 114, 128), font=fs)
    lx = cx0 + 200
    for name, col, s in series:
        if len(s) >= 2:
            d.line([(X(a), Y(b)) for a, b in s], fill=col, width=3)
        for a, b in s:
            d.ellipse([X(a) - 3, Y(b) - 3, X(a) + 3, Y(b) + 3], fill=col)
        d.rectangle([lx, cy0 + 8, lx + 18, cy0 + 12], fill=col)
        d.text((lx + 24, cy0 + 1), name, fill=(55, 65, 81), font=fs)
        lx += 150
    d.line([X(0), cy0, X(0), cy1], fill=(220, 38, 38), width=2)
    d.text((X(0) - 60, cy1 + 4), "提示时刻", fill=(220, 38, 38), font=fs)
    d.text((cx0, cy1 + 4), f"{xa} 秒", fill=(107, 114, 128), font=fs)
    return card
