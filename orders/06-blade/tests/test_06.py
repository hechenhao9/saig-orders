"""#06: model file, feature layout, analyze output contract, head blur, API."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402


def test_model_loads_and_dims():
    m = engine.model()
    assert len(m.w) == len(engine.ZS) + 1 + 512


def test_analyze_empty_image():
    r = engine.analyze(Image.new("RGB", (640, 480), (120, 120, 120)))
    assert r["blade"] is False and r["image"].startswith("data:image") and "人工复核" in r["note"]


def test_samples_contract():
    import json
    man = json.loads((HERE / "samples/manifest.json").read_text("utf-8"))["images"]
    assert len(man) >= 20 and any(x["truth"] == "刀具" for x in man) and any(x["truth"] == "雨伞" for x in man)
    knife = next(x for x in man if x["truth"] == "刀具")
    r = engine.analyze(Image.open(HERE / "samples" / knife["file"]))
    assert 0 <= r["p"] <= 1 and r["zoom"] and r["box"] and r["ms"] < 60000  # 首次调用含模型加载


def test_blur_heads_changes_pixels():
    im = Image.new("RGB", (200, 300), (255, 255, 255))
    d = ImageDraw.Draw(im)
    for x in range(0, 200, 4):
        d.line([(x, 0), (x, 300)], fill=(0, 0, 0))
    ppl = [{"box": [50, 20, 150, 290], "kpts": [[100, 50, 0.9], [95, 45, 0.9], [105, 45, 0.9], [90, 48, 0.9], [110, 48, 0.9]]}]
    out = engine.blur_heads(im, ppl)
    assert out.crop((85, 35, 115, 65)).tobytes() != im.crop((85, 35, 115, 65)).tobytes()
    assert out.crop((0, 250, 40, 300)).tobytes() == im.crop((0, 250, 40, 300)).tobytes()


def test_api_analyze_and_batch():
    from fastapi.testclient import TestClient

    import app as appmod
    c = TestClient(appmod.app)
    m = c.get("/api/manifest").json()
    f = m["images"][0]["file"]
    r = c.post("/api/analyze", json={"sample": f, "ledger": False}).json()
    assert "p" in r and "why" in r
    b = c.post("/api/batch", json={"items": [{"sample": f, "truth": "刀具"}]}).json()
    assert len(b["rows"]) == 1
    assert c.post("/api/analyze", json={"sample": "../../etc/passwd"}).status_code == 404
