"""Synthetic replays with known ground truth, built from COCO val2017 crops.

run_replay(): one still every `step_s` seconds for `minutes`. Pedestrians mill about the street;
normal traffic drives along the road strip OUTSIDE the forbidden zone (must not alarm); a few
vehicles drive INTO the forbidden zone and stay 30–60 s (must alarm). Returns recall and false
alarms per hour with the default confirm_frames.
fast_bike_sequence(): 4 stills per second, a bicycle crossing a crowd at ~25 km/h (should alarm)
and one riding slowly at ~8 km/h (should not).
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from saig import synth  # noqa: E402

import engine  # noqa: E402

FORBIDDEN = [[420, 330], [880, 330], [980, 715], [320, 715]]
ROAD_Y = (250, 300)  # far road strip: normal traffic, outside the zone
ZONES = [{"name": "步行街禁行区", "type": "forbidden", "pts": FORBIDDEN}]
M_PER_PX = 0.02


def half_width(a: dict) -> float:
    crop = synth.pool(a["kind"])[a["idx"] % len(synth.pool(a["kind"]))]
    h = synth.height_at(a["y"]) * synth.SCALE.get(a["kind"], 1.0)
    return crop.width * h / crop.height / 2


def run_replay(minutes: int = 60, step_s: int = 10, seed: int = 7) -> dict:
    rnd = random.Random(seed)
    n = minutes * 60 // step_s
    peds = [{"kind": "person", "idx": rnd.randrange(999), "x": rnd.uniform(60, 1220), "y": rnd.uniform(320, 710)}
            for _ in range(10)]
    # schedule intrusions: about one every 5 minutes, each lasting 3–6 stills
    events = []
    t = rnd.randint(5, 20)
    while t < n - 8:
        dur = rnd.randint(3, 6)
        kind = rnd.choice(["car", "car", "motorcycle", "bicycle", "truck"])
        events.append({"start": t, "end": t + dur, "kind": kind, "idx": rnd.randrange(999),
                       "x": rnd.uniform(470, 830), "y": rnd.uniform(430, 690), "detected": False})
        t += dur + rnd.randint(18, 40)
    cfg = {**engine.DEFAULT_CFG, "zones": ZONES, "m_per_px": M_PER_PX}
    st = engine.SequenceState(cfg)
    false_alarms, alarms = [], []
    for i in range(n):
        for p in peds:  # pedestrians wander
            p["x"] = min(1240, max(40, p["x"] + rnd.uniform(-25, 25)))
            p["y"] = min(712, max(320, p["y"] + rnd.uniform(-12, 12)))
        agents = list(peds)
        # normal traffic on the far road, never inside the zone
        for k in range(2):
            agents.append({"kind": rnd.choice(["car", "bus", "truck", "car"]), "idx": (i // 3 + k * 7),
                           "x": (i * 90 + k * 640) % 1400 - 60, "y": rnd.uniform(*ROAD_Y)})
        # bicycles allowed outside the zone (left/right pavements)
        agents.append({"kind": "bicycle", "idx": i // 4, "x": 120 + (i * 13) % 150, "y": 600})
        live = [e for e in events if e["start"] <= i < e["end"]]
        for e in live:
            agents.append({"kind": e["kind"], "idx": e["idx"], "x": e["x"], "y": e["y"]})
        img = synth.compose2(agents, seed=11)
        r = st.step(img, i * step_s)
        for ev in r["confirmed_events"]:
            if ev["kind"] == "非机动车高速穿行人群":
                continue
            # a hit = the alarm box centre lies within the pasted vehicle's horizontal extent (+40 px)
            hit = [e for e in live if abs((ev["box"][0] + ev["box"][2]) / 2 - e["x"]) < half_width(e) + 40]
            if hit:
                hit[0]["detected"] = True
                alarms.append({"still": i, "kind": ev["kind"], "cls3": ev["cls3"]})
            else:
                false_alarms.append({"still": i, "kind": ev["kind"], "cls3": ev["cls3"], "box": ev["box"]})
    found = sum(e["detected"] for e in events)
    return {"minutes": minutes, "stills": n, "step_s": step_s, "confirm_frames": cfg["confirm_frames"],
            "true_events": len(events), "detected_events": found,
            "recall_pct": round(100 * found / max(1, len(events)), 1),
            "false_alarms": len(false_alarms), "false_alarms_per_hour": round(len(false_alarms) * 60 / minutes, 1),
            "missed": [{"start_s": e["start"] * step_s, "kind": e["kind"]} for e in events if not e["detected"]],
            "false_alarm_list": false_alarms[:20]}


def fast_bike_sequence(seed: int = 3):
    """Return list of (image, t_sec) and the expected labels for the speed test."""
    rnd = random.Random(seed)
    crowd = [{"kind": "person", "idx": rnd.randrange(999), "x": 260 + 70 * k + rnd.uniform(-15, 15),
              "y": rnd.uniform(470, 600)} for k in range(12)]
    frames = []
    for i in range(16):
        t = i * 0.25
        fast_x = 200 + (25 / 3.6) / M_PER_PX * t   # 25 km/h through the crowd
        slow_x = 200 + (8 / 3.6) / M_PER_PX * t    # 8 km/h along the bottom edge
        agents = crowd + [{"kind": "bicycle", "idx": 0, "x": fast_x, "y": 670},
                          {"kind": "bicycle", "idx": 5, "x": slow_x, "y": 380}]
        frames.append((synth.compose2(agents, seed=11), t))
    return frames
