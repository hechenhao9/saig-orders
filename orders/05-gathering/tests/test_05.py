"""Logic and acceptance self-checks for #05 (run: python -m pytest orders/05-gathering/tests -q).

Most tests feed synthetic person boxes straight into GatherState.step_dets, so every border case of the
rules is exact and fast; a few run the real detector on the demo sequences and the web API.
"""
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402

S = HERE / "samples"
M = json.loads((S / "manifest.json").read_text("utf-8"))
FIXED = {"scale_mode": "fixed", "m_per_px": 0.02}   # 50 px = 1 m on the ground
FRI_10 = datetime(2026, 12, 18, 10, 0).timestamp()  # a Friday


def person(x, y, h=150):
    return {"box": [x - 25, y - h, x + 25, y], "conf": 0.9}


def ring(cx, cy, n, r=60):
    return [person(cx + r * math.cos(2 * math.pi * k / n), cy + 0.5 * r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def scatter(n, seed=0):
    import random
    rnd = random.Random(seed)
    return [person(rnd.uniform(60, 1220), rnd.uniform(330, 700)) for _ in range(n)]


def run(frames, cfg=None, t0=FRI_10, step=10):
    st = engine.GatherState({**FIXED, **(cfg or {})})
    out = []
    for i, ps in enumerate(frames):
        r = st.step_dets(ps, t0 + i * step)
        out.append(r)
    return out


def fired(rs, kind=None):
    return [(i, e) for i, r in enumerate(rs) for e in r["events"] if kind is None or e["kind"] == kind]


# ---------------- 围聚
def test_gathering_alerts_once_after_dwell():
    rs = run([ring(640, 520, 9)] * 20)  # 9 people stand together for 200 s
    ev = fired(rs, "围聚")
    assert len(ev) == 1
    assert 9 <= ev[0][0] <= 11          # dwell 90 s at 10 s steps (+ tolerance)
    assert ev[0][1]["n"] == 9 and "停留" in ev[0][1]["rule"]


def test_short_stop_does_not_alert():
    frames = [ring(640, 520, 9)] * 5 + [[]] * 15   # 40 s, then gone
    assert not fired(run(frames), "围聚")


def test_moving_group_never_accumulates_dwell():
    frames = [ring(150 + 60 * i, 520, 9) for i in range(18)]   # walks across at ~1.2 m/s
    assert not fired(run(frames), "围聚")


def test_below_min_people_does_not_alert():
    assert not fired(run([ring(640, 520, 5)] * 20), "围聚")


def test_scattered_people_are_not_a_gathering():
    assert not fired(run([scatter(14, s) for s in range(20)]), "围聚")


def test_gathering_inside_white_zone_is_ignored():
    zone = {"name": "公交站", "type": "white", "pts": [[480, 400], [800, 400], [800, 650], [480, 650]]}
    rs = run([ring(640, 520, 9)] * 20, {"zones": [zone]})
    assert not fired(rs) and rs[-1]["counts"]["whitelisted"] == 9


def test_gathering_during_white_period_is_suppressed_then_needs_fresh_dwell():
    per = [{"name": "早市", "days": [5], "start": "10:00", "end": "10:02"}]   # Friday 10:00–10:02
    rs = run([ring(640, 520, 9)] * 30, {"periods": per})
    ev = fired(rs, "围聚")
    assert rs[3]["time_whitelist"] and any(r["suppressed"] for r in rs[:12])
    assert len(ev) == 1 and ev[0][0] >= 11 + 9  # last suppressed still is step 11, then another 90 s


def test_event_merging_one_alert_for_a_long_gathering():
    frames = [ring(640, 520, 9)] * 60   # 10 minutes, with a 20 s gap (occlusion) in the middle
    frames = frames[:30] + [[]] * 2 + frames[32:]
    assert len(fired(run(frames), "围聚")) == 1


# ---------------- 人数突增
def test_surge_alerts_once():
    frames = [scatter(6, s) for s in range(65)] + [scatter(26, 100 + s) for s in range(15)]
    ev = fired(run(frames), "人数突增")
    assert len(ev) == 1 and ev[0][0] >= 65
    assert ev[0][1]["rise"] >= 6 and ev[0][1]["curve"] and ev[0][1]["baseline"] is not None


def test_slow_rise_is_not_a_surge():
    # +1 person per minute for 15 minutes: count grows a lot, but never fast
    frames = [scatter(6 + i // 6, s) for s, i in enumerate(range(90))]
    assert not fired(run(frames), "人数突增")


def test_surge_needs_baseline_first():
    frames = [scatter(26, s) for s in range(10)]   # busy from the very first frame
    assert not fired(run(frames), "人数突增")


def test_surge_in_white_period_suppressed():
    per = [{"name": "放学", "days": [5], "start": "10:10", "end": "10:30"}]
    frames = [scatter(6, s) for s in range(65)] + [scatter(26, 100 + s) for s in range(15)]
    rs = run(frames, {"periods": per})
    assert not fired(rs, "人数突增") and any(s["kind"] == "人数突增" for r in rs for s in r["suppressed"])


# ---------------- 白名单时段日历
@pytest.mark.parametrize("when,expect", [
    ("2026-12-18T16:35", True),    # Friday inside 16:30–16:45
    ("2026-12-18T16:45", False),   # end is exclusive
    ("2026-12-19T16:35", False),   # Saturday
    ("2026-12-18T23:30", True),    # overnight period starting Friday
    ("2026-12-19T05:59", True),    # ... continues into Saturday morning
    ("2026-12-19T06:00", False),
    ("2027-01-01T12:00", True),    # holiday rule (code 8)
])
def test_time_whitelist_calendar(when, expect):
    cfg = {"periods": [{"name": "放学", "days": [1, 2, 3, 4, 5], "start": "16:30", "end": "16:45"},
                       {"name": "夜市", "days": [5], "start": "22:00", "end": "06:00"},
                       {"name": "节假日", "days": [8], "start": "10:00", "end": "20:00"}],
           "holidays": ["2027-01-01"]}
    assert bool(engine.time_whitelist(datetime.fromisoformat(when).timestamp(), cfg)) is expect


def test_adjusted_workday_counts_as_weekday():
    cfg = {"periods": [{"name": "放学", "days": [1], "start": "16:30", "end": "16:45"}], "workdays": ["2027-02-20"]}
    assert engine.time_whitelist(datetime(2027, 2, 20, 16, 35).timestamp(), cfg)   # a Saturday made a workday


# ---------------- 真实识别 + 接口
def seq(name):
    from PIL import Image
    q = M["sequences"][name]
    st = engine.GatherState({**engine.DEFAULT_CFG, **q["cfg"]})
    return [st.step(Image.open(S / f["file"]), FRI_10 + f["t"]) for f in q["frames"]]


def test_demo_gather_and_pass_sequences():
    assert [e["kind"] for r in seq("gather") for e in r["events"]] == ["围聚"]
    assert not [e for r in seq("pass") for e in r["events"]]
    assert not [e for r in seq("zone") for e in r["events"]]


def test_api_alert_has_snapshot_curve_and_csv():
    from fastapi.testclient import TestClient

    import app as appmod
    c = TestClient(appmod.app)
    q = M["sequences"]["surge"]
    r = c.post("/api/sequence", json={"frames": [{"sample": f["file"], "t": f["t"]} for f in q["frames"]],
                                       "cfg": q["cfg"], "ledger": True, "camera": "pytest", "start": "2026-12-18T10:00"}).json()
    assert r["alert_ids"]
    a = [x for x in c.get("/api/alerts").json() if x["id"] == r["alert_ids"][0]][0]
    assert len(a["snapshots"]) == 2 and a["detail"]["curve"]
    assert c.get(f"/api/evidence/{a['id']}").status_code == 200
    c.post(f"/api/alerts/{a['id']}", json={"status": "误报"})
    assert "误报" in c.get("/api/alerts.csv").text
