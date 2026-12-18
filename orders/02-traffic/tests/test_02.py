"""Acceptance self-checks for #02 (run: python -m pytest orders/02-traffic/tests -q)."""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

S = HERE / "samples"
M = json.loads((S / "manifest.json").read_text("utf-8"))
SQ = [[100, 100], [300, 100], [300, 300], [100, 300]]


def obj(cls3, box, conf=0.9):
    return {"cls3": cls3, "box": box, "conf": conf}


# ---------- 区域判断：用接地点（底边中点）＋内缩裕量 ----------
def test_ground_point_decides_not_box_overlap():
    cfg = {**engine.DEFAULT_CFG, "zones": [{"name": "禁行区", "type": "forbidden", "pts": SQ}]}
    # car body overlaps the zone but its wheels are below it: no event
    assert not engine.zone_events([obj("机动车", [150, 200, 250, 320])], cfg)
    assert engine.zone_events([obj("机动车", [150, 150, 250, 250])], cfg)


def test_margin_rejects_edge_touching():
    cfg = {**engine.DEFAULT_CFG, "margin_px": 8, "zones": [{"name": "z", "type": "forbidden", "pts": SQ}]}
    assert not engine.zone_events([obj("机动车", [150, 200, 250, 296])], cfg)  # 4 px inside the edge
    assert engine.zone_events([obj("机动车", [150, 200, 250, 285])], cfg)


def test_walk_zone_rules_and_pedestrians_never_alarm():
    cfg = {**engine.DEFAULT_CFG, "zones": [{"name": "步行区", "type": "walk", "pts": SQ}]}
    ev = engine.zone_events([obj("机动车", [150, 150, 250, 250]), obj("非机动车", [150, 150, 200, 250]),
                             obj("行人", [150, 150, 200, 250])], cfg)
    assert [e["cls3"] for e in ev] == ["机动车"] and ev[0]["kind"] == "机动车驶入步行区"


def test_rider_is_not_counted_as_pedestrian():
    out = engine.classify([{"cls": 0, "box": [100, 50, 140, 200], "conf": .9}, {"cls": 1, "box": [80, 120, 160, 210], "conf": .9}])
    assert {o["cls3"] for o in out} == {"骑行者", "非机动车"}


# ---------- 真实识别：合成示意图上禁行区内的轿车和摩托车都被提示 ----------
def test_synthetic_zone_scene():
    s = M["synth"][0]
    r = engine.analyze(Image.open(S / s["file"]), {"zones": s["zones"]})
    assert {e["cls3"] for e in r["events"]} == {"机动车", "非机动车"}


def test_single_image_under_one_second():
    img = Image.open(S / M["coco"][0]["file"])
    engine.analyze(img)
    t = time.perf_counter()
    engine.analyze(img)
    assert time.perf_counter() - t < 1.0


# ---------- 连续画面：确认一次、测速、无误报 ----------
def run_seq(name):
    q = M["sequences"][name]
    st = engine.SequenceState(q["cfg"])
    return [(f["t"], st.step(Image.open(S / f["file"]), f["t"])) for f in q["frames"]]


def test_intrusion_confirmed_exactly_once():
    hits = [(t, e) for t, r in run_seq("zone") for e in r["confirmed_events"]]
    assert len(hits) == 1 and hits[0][1]["cls3"] == "机动车" and 15 <= hits[0][0] <= 25


def test_fast_bike_alarm_once_and_speed_accurate():
    hits = [(t, e) for t, r in run_seq("fast") for e in r["confirmed_events"]]
    assert len(hits) == 1
    assert abs(hits[0][1]["kmh"] - 25) <= 3 and hits[0][1]["nearby_people"] >= 3


# ---------- 接口：机位区域可存可取，台账可复核可导出 ----------
def test_api_cameras_ledger_and_csv():
    import app as appmod
    c = TestClient(appmod.app)
    cfg = {"zones": [{"name": "东口禁行区", "type": "forbidden", "pts": SQ}], "m_per_px": 0.03}
    assert c.post("/api/saves/测试机位", json=cfg).json()["ok"]
    assert c.get("/api/saves/测试机位").json()["zones"][0]["name"] == "东口禁行区"
    q = M["sequences"]["zone"]
    r = c.post("/api/sequence", json={"frames": [{"sample": f["file"], "t": f["t"]} for f in q["frames"][:6]],
                                       "cfg": q["cfg"], "ledger": True, "camera": "pytest"}).json()
    assert sum(len(f["confirmed"]) for f in r["frames"]) == 1
    al = [a for a in c.get("/api/alerts").json() if a["camera"] == "pytest"]
    assert al and al[0]["status"] == "待复核"
    c.post(f"/api/alerts/{al[0]['id']}", json={"status": "误报"})
    assert "误报" in c.get("/api/alerts.csv").text
    (HERE / "saves" / "测试机位.json").unlink()


def test_no_identity_output():
    r = engine.analyze(Image.open(S / M["coco"][0]["file"]))
    keys = {k for o in r["objects"] for k in o}
    assert keys == {"cls3", "box", "conf"}
