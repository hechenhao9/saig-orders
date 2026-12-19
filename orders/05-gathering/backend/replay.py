"""Synthetic street replays with known ground truth (COCO val2017 person crops, marked 合成示意).

People are placed on the ground in metres and projected with the same simple pinhole street as
saig.synth (apparent height grows linearly with the foot row), so the ground truth is exact.

build_timeline(): one hour, one still every 10 s, starting Friday 2026-12-18 16:00:
  · background: passers-by (fresh positions every still) + a few slow loiterers, count drifts slowly
  · pass-through groups of 6–9 walking together (must NOT alarm), one slow tour group,
    short stops of a group for ~40 s (must NOT alarm)
  · 围聚 events: people trickle in and stand in a ring round a point for 4–6 min (must alarm)
  · 人数突增 events: +16–22 people pour in within ~30 s and mill about (must alarm)
  · inside the whitelist zone (公交站候车区): a waiting group for 10 min (must NOT alarm)
  · inside the whitelist period 16:30–16:45 (工作日 放学接送): a gathering and a surge (must NOT alarm)
run_detections(): runs the detector once per still and caches the boxes, so the logic can be
re-scored with other settings (whitelist off, parameter sweep) without re-running the detector.
"""
from __future__ import annotations

import math
import random
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from saig import synth, vision  # noqa: E402

import engine  # noqa: E402

W, H = synth.W, synth.H
F = W / 2 / math.tan(math.radians(30))  # hfov 60 deg, same default as the engine
T0 = datetime(2026, 12, 18, 16, 0, 0).timestamp()  # a Friday
Z_NEAR, Z_FAR = 8.8, 18.5


def to_px(X: float, Z: float) -> tuple[float, float]:
    h = F * engine.PERSON_H / Z
    return 640 + X * h / engine.PERSON_H, 230 + (h - 70) * 490 / 150


def to_ground(x: float, y: float) -> tuple[float, float]:
    h = synth.height_at(y)
    s = engine.PERSON_H / h
    return (x - 640) * s, F * s


def x_lim(Z: float, margin_px: float = 70) -> float:
    return (640 - margin_px) * Z / F


def rand_ground(rnd: random.Random, xa: float = -1.0, xb: float = 1.0, za=Z_NEAR, zb=Z_FAR) -> tuple[float, float]:
    Z = rnd.uniform(za, zb)
    L = x_lim(Z)
    return rnd.uniform(xa * L, xb * L), Z


# whitelist zone: bus stop waiting area at the left front of the scene (ground metres -> px polygon)
BUS_STOP_G = [(-4.3, 9.0), (-1.7, 9.0), (-2.1, 12.2), (-5.6, 12.2)]
BUS_STOP = [[round(v) for v in to_px(*p)] for p in BUS_STOP_G]
PERIODS = [{"name": "放学接送", "days": [1, 2, 3, 4, 5], "start": "16:30", "end": "16:45"},
           {"name": "周末集市", "days": [6, 7, 8], "start": "10:00", "end": "20:00"}]
HOLIDAYS = ["2027-01-01 元旦"]
CFG = {"zones": [{"name": "公交站候车区", "type": "white", "pts": BUS_STOP}], "periods": PERIODS, "holidays": HOLIDAYS}


def in_bus_stop(X, Z) -> bool:
    return vision.point_in_poly(to_px(X, Z), BUS_STOP)


def build_timeline(seed: int = 7, minutes: int = 60, step_s: int = 10):
    """Return (frames, gt). frames: [{t, agents:[{idx, flip, X, Z}], truth}], gt: list of events."""
    rnd = random.Random(seed)
    n = minutes * 60 // step_s
    j = lambda m: m * 60 + rnd.randint(-30, 30)  # noqa: E731  jittered minute -> seconds

    def free_spot(xa=-0.75, xb=0.75):
        while True:
            X, Z = rand_ground(rnd, xa, xb, 10.0, 16.5)
            if not in_bus_stop(X, Z) and math.dist((X, Z), (-3.4, 10.6)) > 5:
                return X, Z

    gt = []
    for kind, m, dur, expect in [("围聚", 4, 5, True), ("人数突增", 12, 4, True), ("围聚", 19, 5, True),
                                 ("围聚", 31, 10, False), ("人数突增", 36, 4, False),
                                 ("围聚", 46, 5, True), ("人数突增", 53, 4, True)]:
        e = {"kind": kind, "start": j(m), "dur": dur * 60, "expect": expect, "detected": False, "alert_t": None,
             "suppressed": False, "why": "" if expect else "白名单时段 放学接送 16:30–16:45"}
        if kind == "围聚":
            e["center"] = free_spot()
            e["n"] = rnd.randint(8, 12)
            e["radius"] = e["n"] * rnd.uniform(0.95, 1.1) / (2 * math.pi)
            e["arrive_s"] = rnd.randint(15, 20)
            e["members"] = [{"idx": rnd.randrange(999), "flip": rnd.random() < .5} for _ in range(e["n"])]
        else:
            e["n"] = rnd.randint(16, 22)
            e["side"] = rnd.choice([(-0.9, 0.1), (-0.1, 0.9)])
        gt.append(e)
    gt.append({"kind": "围聚", "start": j(17), "dur": 600, "expect": False, "detected": False, "alert_t": None,
               "suppressed": False, "why": "白名单区 公交站候车区", "zone": True, "n": rnd.randint(7, 9),
               "members": [{"idx": rnd.randrange(999), "flip": rnd.random() < .5} for _ in range(9)],
               "spots": []})
    bus = gt[-1]
    while len(bus["spots"]) < bus["n"]:
        X, Z = rnd.uniform(-5.4, -1.9), rnd.uniform(9.2, 12.0)
        if in_bus_stop(X, Z) and all(math.dist((X, Z), s) > 0.55 for s in bus["spots"]):
            bus["spots"].append((X, Z))
    # distractors that must never alarm
    groups = [{"start": j(m), "n": rnd.randint(6, 9), "Z": rnd.uniform(10, 16), "v": rnd.choice([-1.3, 1.2]),
               "kind": "路过人群"} for m in (2, 8, 15, 23, 29, 44, 50, 57)]
    groups.append({"start": j(25), "n": 8, "Z": 12.5, "v": 0.35, "kind": "慢速游览团"})
    for g in groups:
        g["off"] = [(rnd.uniform(-1.0, 1.0), rnd.uniform(-0.8, 0.8)) for _ in range(g["n"])]
        g["members"] = [{"idx": rnd.randrange(999), "flip": g["v"] < 0} for _ in range(g["n"])]
    stops = [{"start": j(m), "n": 7, "center": free_spot(), "members": [{"idx": rnd.randrange(999), "flip": False} for _ in range(7)]}
             for m in (10, 27, 49)]
    loiter = [{"idx": rnd.randrange(999), "flip": rnd.random() < .5, "p": list(rand_ground(rnd))} for _ in range(3)]

    frames = []
    for i in range(n):
        t = i * step_s
        ag, truth = [], {"bg": 0, "events": []}
        # background passers-by: count drifts 7 -> 12 over the hour (slow, must not count as a surge)
        nbg = max(3, round(7 + 5 * t / 3600 + rnd.gauss(0, 1.2)))
        for _ in range(nbg):
            X, Z = rand_ground(rnd)
            ag.append({"idx": rnd.randrange(999), "flip": rnd.random() < .5, "X": X, "Z": Z})
        for lo in loiter:
            lo["p"][0] = max(-x_lim(lo["p"][1]), min(x_lim(lo["p"][1]), lo["p"][0] + rnd.uniform(-0.6, 0.6)))
            lo["p"][1] = max(Z_NEAR, min(Z_FAR, lo["p"][1] + rnd.uniform(-0.4, 0.4)))
            ag.append({"idx": lo["idx"], "flip": lo["flip"], "X": lo["p"][0], "Z": lo["p"][1]})
        truth["bg"] = len(ag)
        for g in groups:
            dt = t - g["start"]
            if dt < 0:
                continue
            x0 = (-x_lim(g["Z"]) - 1 if g["v"] > 0 else x_lim(g["Z"]) + 1) + g["v"] * dt
            if abs(x0) > x_lim(g["Z"]) + 2.5:
                continue
            for (ox, oz), mem in zip(g["off"], g["members"]):
                ag.append({**mem, "X": x0 + ox, "Z": g["Z"] + oz})
            truth["events"].append(g["kind"])
        for s in stops:
            if s["start"] <= t < s["start"] + 40:
                for k, mem in enumerate(s["members"]):
                    a = 2 * math.pi * k / len(s["members"])
                    ag.append({**mem, "X": s["center"][0] + 1.1 * math.cos(a), "Z": s["center"][1] + 0.9 * math.sin(a)})
                truth["events"].append("短暂停留")
        for e in gt:
            dt = t - e["start"]
            if dt < 0 or dt >= e["dur"] + 40:
                continue
            truth["events"].append(e["kind"] + ("" if e["expect"] else "（白名单）"))
            if e.get("zone"):
                for (X, Z), mem in zip(e["spots"], e["members"]):
                    ag.append({**mem, "X": X + rnd.uniform(-0.1, 0.1), "Z": Z + rnd.uniform(-0.1, 0.1)})
            elif e["kind"] == "围聚":
                k_in = min(e["n"], 1 + int(dt // e["arrive_s"]))
                if dt >= e["dur"]:  # dispersing
                    k_in = max(0, e["n"] - int((dt - e["dur"]) // 5) * 3)
                for k in range(k_in):
                    a = 2 * math.pi * k / e["n"] + 0.3
                    ag.append({**e["members"][k], "X": e["center"][0] + e["radius"] * math.cos(a) + rnd.uniform(-.12, .12),
                               "Z": e["center"][1] + 0.9 * e["radius"] * math.sin(a) + rnd.uniform(-.12, .12)})
            else:  # surge: pour in within 30 s, mill about, leave within 40 s
                frac = min(1.0, (dt + step_s) / 30) if dt < e["dur"] else max(0.0, 1 - (dt - e["dur"]) / 40)
                for _ in range(round(e["n"] * frac)):
                    X, Z = rand_ground(rnd, *e["side"])
                    ag.append({"idx": rnd.randrange(999), "flip": rnd.random() < .5, "X": X, "Z": Z})
        truth["n"] = len(ag)
        frames.append({"t": t, "agents": ag, "truth": truth})
    return frames, gt


def render_frame(agents: list[dict]):
    out = []
    for a in agents:
        x, y = to_px(a["X"], a["Z"])
        if 20 <= x <= W - 20 and 300 <= y <= H - 2:
            out.append({"kind": "person", "idx": a["idx"], "flip": a.get("flip", False), "x": x, "y": y})
    return synth.compose2(out, seed=17)


def run_detections(frames, cfg=None, log_every: int = 60) -> list[dict]:
    """Detector once per still; returns [{t, dets, ms}] for re-scoring the logic offline."""
    c = {**engine.DEFAULT_CFG, **(cfg or {})}
    out = []
    t_start = time.time()
    for i, fr in enumerate(frames):
        img = render_frame(fr["agents"])
        dets, ms = vision.detect(img, classes=[0], conf=float(c["conf"]), model=c["model"])
        out.append({"t": fr["t"], "dets": [{"box": d["box"], "conf": d["conf"]} for d in dets], "ms": round(ms, 1),
                    "truth_n": fr["truth"]["n"]})
        if log_every and i % log_every == 0:
            print(f"  still {i}/{len(frames)}  {len(dets)} people  {ms:.0f} ms  ({time.time() - t_start:.0f} s)", flush=True)
    return out


def score(dets_log, gt, cfg: dict, size=(W, H)) -> dict:
    """Run the rule logic over cached detections and score it against the ground truth."""
    st = engine.GatherState({**engine.DEFAULT_CFG, **cfg})
    gt = [dict(e, detected=False, alert_t=None, suppressed=False) for e in gt]
    alerts, false_alarms, side = [], [], []
    for fr in dets_log:
        ts = T0 + fr["t"]
        r = st.step_dets(fr["dets"], ts, size)
        for s in r["suppressed"]:
            for e in gt:
                if not e["expect"] and e["kind"] == s["kind"] and e["start"] <= fr["t"] <= e["start"] + e["dur"] + 90:
                    e["suppressed"] = True
        for ev in r["events"]:
            t = fr["t"]
            rec = {"t": t, "clock": datetime.fromtimestamp(ts).strftime("%H:%M:%S"), "kind": ev["kind"],
                   "n": ev["n"], "rule": ev["rule"]}
            if ev["kind"] == "围聚":
                rec["where_m"] = [round(v, 1) for v in to_ground(*ev["center_px"])]
            hit = None
            for e in gt:
                if e["kind"] != ev["kind"] or not (e["start"] <= t <= e["start"] + e["dur"] + 90):
                    continue
                if ev["kind"] == "围聚":
                    c = e.get("center") or (sum(p[0] for p in e["spots"]) / len(e["spots"]),
                                            sum(p[1] for p in e["spots"]) / len(e["spots"]))
                    if math.dist(c, rec["where_m"]) > 4.0:
                        continue
                hit = e
                break
            if hit is not None and hit["expect"]:
                rec["match"] = "命中"
                if not hit["detected"]:
                    hit.update(detected=True, alert_t=t)
                else:
                    rec["match"] = "重复提示"
                    false_alarms.append(rec)
            elif hit is not None:
                rec["match"] = "白名单内仍提示（误报）"
                false_alarms.append(rec)
            elif any(e["expect"] and e["start"] <= t <= e["start"] + e["dur"] + 90 for e in gt):
                rec["match"] = "真实事件期间的另一类提示（伴随）"
                side.append(rec)
            else:
                rec["match"] = "误报"
                false_alarms.append(rec)
            alerts.append(rec)
    hours = len(dets_log) * (dets_log[1]["t"] - dets_log[0]["t"]) / 3600
    out = {"alerts": len(alerts), "false_alarms": len(false_alarms),
           "false_alarms_per_hour": round(len(false_alarms) / hours, 2), "side_alerts": len(side)}
    for kind in ("人数突增", "围聚"):
        ev = [e for e in gt if e["kind"] == kind and e["expect"]]
        found = [e for e in ev if e["detected"]]
        out[kind] = {"events": len(ev), "detected": len(found), "recall_pct": round(100 * len(found) / max(1, len(ev)), 1),
                     "delay_s": [e["alert_t"] - e["start"] for e in found]}
    wl = [e for e in gt if not e["expect"]]
    out["whitelist"] = [{"kind": e["kind"], "why": e["why"], "start_clock": datetime.fromtimestamp(T0 + e["start"]).strftime("%H:%M"),
                         "alarmed": any(a["match"].startswith("白名单") and a["kind"] == e["kind"]
                                        and e["start"] <= a["t"] <= e["start"] + e["dur"] + 90 for a in alerts),
                         "recognised_and_suppressed": e["suppressed"]} for e in wl]
    out["alert_list"] = alerts
    return out
