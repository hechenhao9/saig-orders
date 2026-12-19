"""#09: query parsing, colour naming, joint person conditions, gallery search/filters/export."""
import io
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402

NOW = datetime(2026, 12, 19, 18, 0)


def test_parse_classic_sentence():
    c = engine.parse("下午3点后穿红外套、背黑色双肩包的人", now=NOW)
    assert c["hours"] == [15, 24]
    assert c["person"]["upper"] == "红"
    assert c["bag"] == {"type": "双肩包", "color": "黑", "word": "双肩包"}
    assert "3点" not in c["clip_text"] and "后" not in c["clip_text"][:1]


@pytest.mark.parametrize("q,hours", [
    ("上午9点到11点", [9, 11]), ("晚上8点到10点之间", [20, 22]), ("15:30以前", [0, 15.5]), ("三点半左右", [15, 16]),
    ("下午", [12, 18]), ("凌晨", [0, 6]), ("10点", [10, 11]),
])
def test_parse_times(q, hours):
    assert engine.parse(q + "的人", now=NOW)["hours"] == hours


def test_parse_camera_day_vehicle_lower():
    c = engine.parse("昨天2号摄像头白色轿车", cameras=["2号摄像头·步行街北口"], now=NOW)
    assert c["day"] == "2026-12-18" and c["camera"] in ("2号", "2号摄像头·步行街北口")
    assert c["vehicle"]["type"] == "汽车" and c["vehicle"]["color"] == "白"
    c = engine.parse("穿蓝色衬衫黑裤子的男人", now=NOW)
    assert c["person"] == {"upper": "蓝", "lower": "黑", "upper_text": "蓝色衬衫", "lower_text": "黑裤子"}
    c = engine.parse("穿白衣服背书包的学生", now=NOW)
    assert c["bag"]["color"] is None  # "白" belongs to the clothes, not the bag


def test_pixel_colors():
    px = np.array([[220, 30, 30], [20, 20, 20], [240, 240, 240], [30, 60, 200], [240, 210, 20], [40, 160, 60], [128, 128, 128],
                   [120, 70, 30]], np.uint8)
    names = [engine.COLORS[i] for i in engine.pixel_colors(px)]
    assert names == ["红", "黑", "白", "蓝", "黄", "绿", "灰", "棕"]


def test_joint_conditions_same_person():
    red = [0.0] * 12
    red[0] = 0.8
    black = [0.0] * 12
    black[9] = 0.9
    a = {"kind": "人", "box": [0, 0, 10, 30], "conf": 0.9, "upper": red, "lower": black, "bags": []}
    b = {"kind": "人", "box": [20, 0, 30, 30], "conf": 0.9, "upper": black, "lower": black,
         "bags": [{"type": "双肩包", "conf": 0.8, "box": [20, 5, 28, 15], "hist": black}]}
    c = engine.parse("穿红外套背黑色双肩包的人", now=NOW)
    s_split, _, _ = engine.attr_score([a, b], c)  # coat on one person, bag on another
    a2 = dict(a, bags=b["bags"])
    s_joint, idx, why = engine.attr_score([a2], c)
    assert s_joint > 0.85 and s_split < 0.6 and idx == 0 and any("✓" in w for w in why)


def _scene(color, bag=False):
    im = Image.new("RGB", (640, 480), (150, 150, 150))
    d = ImageDraw.Draw(im)
    d.rectangle([280, 120, 360, 260], fill=color)
    d.rectangle([290, 260, 350, 400], fill=(20, 20, 20))
    d.ellipse([300, 70, 340, 118], fill=(230, 190, 160))
    b = io.BytesIO()
    im.save(b, "JPEG")
    return b.getvalue()


@pytest.fixture()
def gal(tmp_path, monkeypatch):
    import gallery
    return gallery.Gallery(tmp_path)


def test_gallery_add_dedup_search_filters(gal):
    t1 = datetime(2026, 12, 19, 10, 0).timestamp()
    t2 = datetime(2026, 12, 19, 16, 0).timestamp()
    a = gal.add(_scene((210, 30, 30)), "a.jpg", "1号摄像头", t1)
    b = gal.add(_scene((30, 60, 210)), "b.jpg", "2号摄像头", t2)
    assert not a["dup"] and gal.add(_scene((210, 30, 30)), "a.jpg", "1号摄像头", t1)["dup"]
    assert len(gal) == 2
    r = gal.search("下午3点后的人", 10)
    assert [x["id"] for x in r["results"]] == [b["id"]] and r["filtered"]["time"] == 1
    r = gal.search("1号摄像头 红色衣服", 10)
    assert [x["id"] for x in r["results"]] == [a["id"]]
    r = gal.search("红色衣服", 10)
    assert r["results"][0]["id"] == a["id"] and r["ms"] < 30000


def test_export_zip(gal, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("SAIG09_DIR", str(gal.root))
    import importlib

    import app as appmod
    importlib.reload(appmod)
    c = TestClient(appmod.app)
    i = gal.add(_scene((210, 30, 30)), "a.jpg", "1号摄像头", datetime(2026, 12, 19, 10, 0).timestamp())["id"]
    appmod.G._load()
    r = c.post("/api/export", json={"ids": [i], "q": "红衣服"})
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "清单.csv" in names and any(n.endswith(".jpg") for n in names)
    assert "红衣服" in z.read("清单.csv").decode("utf-8-sig")
    assert c.post("/api/search", json={"q": ""}).status_code == 400


def test_filename_and_metadata_csv():
    import gallery
    cam, ts = gallery.name_meta("CAM-01_20261219_163021.jpg")
    assert cam == "01号摄像头" and datetime.fromtimestamp(ts) == datetime(2026, 12, 19, 16, 30, 21)
    assert gallery.name_meta("IMG_1234.jpg") == (None, None)
    m = gallery.read_metadata_csv("\ufefffile,camera,time\na.jpg,东门,2026-12-19 15:10:00\nb.jpg,,\n")
    assert m["a.jpg"]["camera"] == "东门" and datetime.fromtimestamp(m["a.jpg"]["ts"]).hour == 15
    assert m["b.jpg"] == {"camera": None, "ts": None}


def test_llm_refine_fills_gaps_and_validates(monkeypatch):
    from saig import llm
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {"day": "昨天", "hours": [17, 18], "upper": "黑", "lower": "紫红",
                                                        "bag": {"type": "行李箱", "color": "黑"}, "camera": "不存在的门",
                                                        "visual": "穿黑衣服拖行李箱的人", "want_person": True})
    c = engine.parse("五点多穿得一身黑拖着箱子的人", ["北门"])
    c = engine.llm_refine("五点多穿得一身黑拖着箱子的人", c, ["北门"])
    assert c["ai"]["used"] and c["person"].get("upper") == "黑"
    assert "lower" not in c["person"]          # 非法颜色被丢弃
    assert c.get("camera") is None              # 不存在的摄像头被丢弃
    assert c["clip_text"] == "穿黑衣服拖行李箱的人"


def test_llm_refine_offline_fallback(monkeypatch):
    from saig import llm
    monkeypatch.setattr(llm, "enabled", lambda: False)
    c = engine.llm_refine("下午3点红衣服", engine.parse("下午3点红衣服"))
    assert c["ai"]["used"] is False and c["hours"] == [15, 16]


def test_garment_phrases_feed_the_rerank():
    p = engine.parse("穿藏青色毛衣、深灰色牛仔裤的人", now=NOW)["person"]
    assert p["upper_text"] == "藏青色毛衣" and p["lower_text"] == "深灰色牛仔裤"
    assert "upper_text" not in engine.parse("穿红衣服的人", now=NOW)["person"]  # no garment type: nothing to re-rank
    assert engine.garment_texts({"person": {}}) == {}


def test_text_encoder_works_without_tokenizers_package(monkeypatch):
    """A fresh install may lack the `tokenizers` wheel (or have 1.x without BertWordPieceTokenizer)."""
    from saig import cnclip
    texts = ["下午3点后穿红外套、背黑色双肩包的人", "穿白色T恤的人", "cosplay ABC-123，hello！"]
    cnclip._tok.cache_clear()
    monkeypatch.setitem(sys.modules, "tokenizers", None)  # import now raises ImportError
    pure = [cnclip._tok()(t) for t in texts]
    assert cnclip.embed_texts(texts).shape == (3, 512)
    cnclip._tok.cache_clear()
    monkeypatch.undo()
    try:
        import tokenizers  # noqa: F401
    except ImportError:
        return
    assert [cnclip._tok()(t) for t in texts] == pure
