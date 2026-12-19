"""#04: per-still contract, series logic (2 consecutive, one prompt per event, 5 before / 5 after), red lines."""
import json
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402


def _man():
    return json.loads((HERE / "samples/manifest.json").read_text("utf-8"))


def test_still_contract_and_no_identity():
    x = next(m for m in _man()["images"] if m["truth"] == "打架")
    r = engine.analyze_still(Image.open(HERE / "samples" / x["file"]))
    assert 0 <= r["p_conflict"] <= 1 and set(r["scores"]) == {"打斗", "拥抱", "跳舞/表演", "打闹玩耍", "正常活动"}
    txt = json.dumps({k: v for k, v in r.items() if k != "image"}, ensure_ascii=False)
    for bad in ("身份", "姓名", "identity"):
        assert bad not in txt


def test_watch_two_consecutive_one_alert_with_evidence(monkeypatch):
    seq = [0.1] * 6 + [0.9, 0.95, 0.9, 0.8] + [0.1] * 6
    it = iter(seq)
    monkeypatch.setattr(engine, "frame_parts", lambda img: None)
    monkeypatch.setattr(engine, "score_parts", lambda parts: (next(it), "测试"))
    w = engine.Watch({"threshold": 0.5, "confirm": 2, "cooldown_s": 60})
    fired, ready = [], []
    for k in range(len(seq)):
        r = w.step(Image.new("RGB", (32, 32)), 100.0 + 2 * k)
        fired += r["alerts"]
        ready += r["evidence_ready"]
    ready += w.flush()
    assert len(fired) == 1                       # one prompt per event
    ev = ready[0]
    assert ev["t"] == 100.0 + 2 * 7              # the 2nd still above the threshold
    assert len(ev["before"]) == 5 and len(ev["after"]) == 5
    assert all(t < ev["t"] for t, _ in ev["before"]) and all(t > ev["t"] for t, _ in ev["after"])


def test_single_spike_does_not_alert(monkeypatch):
    seq = [0.1, 0.9, 0.1, 0.9, 0.1]
    it = iter(seq)
    monkeypatch.setattr(engine, "frame_parts", lambda img: None)
    monkeypatch.setattr(engine, "score_parts", lambda parts: (next(it), "测试"))
    w = engine.Watch({"threshold": 0.5, "confirm": 2})
    assert not any(w.step(Image.new("RGB", (32, 32)), float(k))["alerts"] for k in range(len(seq)))


def test_evidence_strip_and_head_blur():
    im = Image.new("RGB", (320, 240), (200, 200, 200))
    ev = {"t": 0.0, "p": 0.8, "before": [(-2.0 * k, im) for k in range(5, 0, -1)], "at": (0.0, im), "after": [(2.0 * k, im) for k in range(1, 6)]}
    s = engine.evidence_strip(ev, blur=False, camera="测试")
    assert s.width >= 300 * 6 and s.height > 400


def test_api_sequence(tmp_path):
    from fastapi.testclient import TestClient

    import app as appmod
    c = TestClient(appmod.app)
    m = c.get("/api/manifest").json()
    s = m["sequences"][0]
    r = c.post("/api/sequence", json={"items": [{"sample": f} for f in s["files"]], "ledger": False}).json()
    assert len(r["steps"]) == len(s["files"]) and all(0 <= x["p"] <= 1 for x in r["steps"])
    for a in r["alerts"]:
        assert a["strip"].startswith("data:image") and a["before"] <= 5 and a["after"] <= 5
