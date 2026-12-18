"""Acceptance self-checks for #03 (run: python -m pytest orders/03-fall/tests -q)."""
import io
import json
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

S = HERE / "samples"
M = json.loads((S / "manifest.json").read_text("utf-8"))


def run(it):
    return engine.analyze(Image.open(S / it["file"]))


def test_sample_answers():
    for it in M["images"]:
        r = run(it)
        if it["truth"] == "有人倒地":
            assert r["n_down"] >= 1, it["file"]
        else:
            assert r["n_down"] == 0, it["file"]


def test_hold_time_and_single_alert():
    for hold in (5, 10, 15):
        w = engine.Watch({"hold_s": hold})
        hits = [f["t"] for f in M["sequence"]["frames"] if w.step(Image.open(S / f["file"]), f["t"])["alerts"]]
        assert hits == [M["sequence"]["truth"]["fall_at"] + hold]   # alert exactly when the hold time is reached, once
        assert hits[0] - M["sequence"]["truth"]["fall_at"] <= 15


def test_quick_squat_never_alerts():
    # the squatting person is visible 7 s; even with the shortest hold (5 s) the squatter must not alert
    w = engine.Watch({"hold_s": 5})
    for f in M["sequence"]["frames"]:
        r = w.step(Image.open(S / f["file"]), f["t"])
        for a in r["alerts"]:
            assert a["box"][0] > 600 and a["box"][2] < 1050  # only the lying person in the middle


def test_heads_blurred_in_snapshot():
    img = Image.open(S / M["images"][4]["file"]).convert("RGB")
    r = engine.analyze(img)
    p = r["people"][0]
    hb = [int(v) for v in engine.head_box(p)]
    blurred = engine.blur_heads(img, r["people"])
    a = np.asarray(img.crop(hb), float)
    b = np.asarray(blurred.crop(hb), float)
    assert np.abs(np.diff(b, axis=1)).mean() < 0.6 * np.abs(np.diff(a, axis=1)).mean()


def test_speed_under_one_second():
    img = Image.open(S / M["images"][0]["file"])
    engine.analyze(img)
    t = time.perf_counter()
    engine.analyze(img)
    assert time.perf_counter() - t < 1.0


def test_no_identity_fields():
    r = engine.analyze(Image.open(S / M["images"][0]["file"]))
    for p in r["people"]:
        assert not {"face", "name", "id_card", "identity"} & set(p)


def test_api_alert_card_has_snapshot_time_place():
    import app as appmod
    c = TestClient(appmod.app)
    fr = [{"sample": f["file"], "t": f["t"]} for f in M["sequence"]["frames"][:13]]
    r = c.post("/api/sequence", json={"frames": fr, "cfg": {"hold_s": 5}, "ledger": True, "camera": "pytest广场"}).json()
    assert sum(len(f["alerts"]) for f in r["frames"]) == 1
    a = [x for x in c.get("/api/alerts").json() if x["camera"] == "pytest广场"][0]
    assert a["snapshots"] and "持续" in a["title"] and "画面位置" in a["title"] and a["ts"] > 0
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/alerts/{a['id']}/evidence.zip").content))
    names = z.namelist()
    assert "提示卡.txt" in names and any(n.startswith("截图_") for n in names)
    c.post(f"/api/alerts/{a['id']}", json={"status": "误报"})
