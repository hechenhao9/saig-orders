"""#08: default-off switch, periods across midnight, two-frame confirmation, red lines (no identity, head pixelated)."""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("SAIG08_DIR", str(tmp_path))
    for m in ("app",):
        sys.modules.pop(m, None)
    import app as appmod
    return appmod


def test_switch_default_off_and_persisted(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    appmod = _app(tmp_path, monkeypatch)
    c = TestClient(appmod.app)
    s = c.get("/api/settings").json()
    assert s["enabled"] is False and s["active_now"] is False
    s = c.post("/api/settings", json={"enabled": True, "who": "张警官"}).json()
    assert s["enabled"] and s["enabled_by"] == "张警官" and s["log"][0]["action"] == "开启提示"
    # a new process reads the same SQLite file
    sys.modules.pop("app", None)
    import app as app2
    assert app2.settings()["enabled"] is True


def test_periods_cross_midnight(tmp_path, monkeypatch):
    appmod = _app(tmp_path, monkeypatch)
    per = [{"days": [4], "from": "20:00", "to": "06:00"}]  # Friday night
    fri22 = datetime(2026, 12, 18, 22, 0).timestamp()      # 2026-12-18 is a Friday
    sat03 = datetime(2026, 12, 19, 3, 0).timestamp()
    sat22 = datetime(2026, 12, 19, 22, 0).timestamp()
    fri12 = datetime(2026, 12, 18, 12, 0).timestamp()
    assert appmod.in_periods(per, fri22)[0] and appmod.in_periods(per, sat03)[0]
    assert not appmod.in_periods(per, sat22)[0] and not appmod.in_periods(per, fri12)[0]
    assert appmod.in_periods([], fri12)[0]


def test_auto_off(tmp_path, monkeypatch):
    appmod = _app(tmp_path, monkeypatch)
    s = {**appmod.DEFAULT_SETTINGS, "enabled": True, "enabled_at": time.time() - 3 * 3600, "auto_off_hours": 2}
    appmod._save(s, "t", "测试")
    assert appmod.settings()["enabled"] is False


def test_two_frame_confirmation_rules():
    h = np.full(108, 1 / 108, np.float32).tolist()
    other = np.zeros(108, np.float32)
    other[5] = 1
    p = {"hist": h}
    prev = [{"ts": 100.0, "kind": engine.KIND_COVER, "hist": h}]
    assert engine.match_previous(p, engine.KIND_COVER, 105.0, prev)            # 5 s later, same colours
    assert not engine.match_previous(p, engine.KIND_COVER, 100.5, prev)        # < 1 s: same frame burst
    assert not engine.match_previous(p, engine.KIND_COVER, 140.0, prev)        # > 30 s: not "持续"
    assert not engine.match_previous(p, engine.KIND_BIG, 105.0, prev)          # other kind
    assert not engine.match_previous({"hist": other.tolist()}, engine.KIND_COVER, 105.0, prev)  # different clothes


def test_pixelate_head_only():
    im = Image.new("RGB", (200, 300), (255, 255, 255))
    d = ImageDraw.Draw(im)
    for x in range(0, 200, 4):
        d.line([(x, 0), (x, 300)], fill=(0, 0, 0))
    out = engine.pixelate(im.copy(), [80, 20, 120, 60])
    assert out.crop((85, 25, 115, 55)).tobytes() != im.crop((85, 25, 115, 55)).tobytes()
    assert out.crop((0, 200, 60, 300)).tobytes() == im.crop((0, 200, 60, 300)).tobytes()


def test_analyze_contract_and_no_identity():
    man = json.loads((HERE / "samples/manifest.json").read_text("utf-8"))["images"]
    x = next(m for m in man if m["truth"] == engine.KIND_COVER)
    r = engine.analyze(Image.open(HERE / "samples" / x["file"]))
    assert r["people"]
    p = r["people"][0]
    assert set(p) >= {"box", "head", "cover_p", "big_p", "kinds", "looks_head", "looks_body"}
    txt = json.dumps({k: v for k, v in p.items() if k != "hist"}, ensure_ascii=False)
    for bad in ("身份", "姓名", "face_id", "identity"):
        assert bad not in txt


def test_api_off_means_no_ledger(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    appmod = _app(tmp_path, monkeypatch)
    c = TestClient(appmod.app)
    man = c.get("/api/manifest").json()["images"]
    x = next(m for m in man if m["truth"] == engine.KIND_COVER)
    r = c.post("/api/sequence", json={"items": [{"sample": x["file"], "dt": 0}, {"sample": x["file"], "dt": 5, "shift": True}],
                                      "camera": "测试机位"}).json()["frames"]
    assert r[-1]["active"] is False and r[-1]["alerts"] == []
