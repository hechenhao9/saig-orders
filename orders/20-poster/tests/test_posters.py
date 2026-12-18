"""#20 自测：出图、印刷尺寸与出血、价格联动、极限词拦截、AI 标识读回、照片上传。"""
import io
import os
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
TMP = tempfile.mkdtemp(prefix="shop20test_")
os.environ["SHOP_DATA"] = TMP
os.environ["SHOP_ONLY"] = "20"
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE))

from shop import db  # noqa: E402

db.use(Path(TMP) / "shop.db")

import o20_aigc as aigc  # noqa: E402
import o20_build as build  # noqa: E402
import o20_copy as copymod  # noqa: E402


@pytest.fixture(scope="module")
def info():
    db.init()
    return build.build()


def test_nine_outputs_all_preflight_ok(info):
    assert len([i for i in info["items"] if i["kind"] == "print"]) == 3
    assert len([i for i in info["items"] if i["kind"] == "social"]) == 6
    for it in info["items"]:
        assert it["preflight"]["ok"], (it["name"], it["preflight"]["issues"])


def test_print_sizes_and_boxes(info):
    import pikepdf
    out = build.data_dir() / "out"
    want = {"海报1_招牌鱼籽炸酱面_A2": (420, 594), "海报2_扫码点单和会员_A2": (420, 594), "菜单_A3": (297, 420)}
    k = 25.4 / 72
    for it in info["items"]:
        if it["kind"] != "print":
            continue
        tw, th = want[it["name"]]
        assert it["px"] == [round((tw + 6) * 300 / 25.4), round((th + 6) * 300 / 25.4)]
        for key in ("pdf_marks", "pdf_bleed"):
            with pikepdf.open(out / it["files"][key]) as pdf:
                pg = pdf.pages[0].obj
                t = [float(v) * k for v in pg["/TrimBox"]]
                b = [float(v) * k for v in pg["/BleedBox"]]
                assert abs((t[2] - t[0]) - tw) < 0.1 and abs((t[3] - t[1]) - th) < 0.1
                assert abs((b[2] - b[0]) - (tw + 6)) < 0.1 and abs((b[3] - b[1]) - (th + 6)) < 0.1
    for it in info["items"]:
        if it["kind"] == "social":
            assert it["px"] == [1242, 1656]


def test_every_ai_file_carries_both_labels(info):
    rows = build.label_audit(build.data_dir() / "out", info["items"])
    assert rows and all(r["ok"] for r in rows)
    ai_rows = [r for r in rows if r["contains_ai"]]
    assert len(ai_rows) >= 20
    for r in ai_rows:
        assert r["explicit"] is True and r["implicit"] != "缺失"


def test_metadata_roundtrip(tmp_path):
    from PIL import Image
    m = aigc.meta("test", "x")
    im = Image.new("RGB", (32, 32))
    aigc.save_png(im, tmp_path / "a.png", m)
    aigc.save_jpeg(im, tmp_path / "a.jpg", m)
    for f in ("a.png", "a.jpg"):
        r = aigc.read(tmp_path / f)
        assert r["fields"]["Label"] == "1" and r["fields"]["ProduceID"] == m["ProduceID"]
    assert "EXIF UserComment" in aigc.read(tmp_path / "a.jpg")["where"]


def test_price_change_flows_into_menu_and_copy():
    item = [m for m in db.menu() if m["name"] == "鱼籽炸酱面"][0]
    db.update_item(item["id"], price=1900)
    info2 = build.build()
    assert info2["prices"]["鱼籽炸酱面"] == 1900
    c = copymod.default_copy(db.shop(), db.menu())
    assert "鱼籽炸酱面 19 元" in c["dp_body"]
    menu_doc = build.menu_board(db.shop(), db.menu())
    assert any(t["text"] == "19" for t in menu_doc.texts)
    db.update_item(item["id"], price=1800)


@pytest.mark.parametrize("text,word", [("全武汉最好吃的炸酱面", "最"), ("正宗老北京", "正宗"), ("绿豆汤清热解暑", "清热"),
                                       ("销量第一", "第一"), ("吃了养生", "养生"), ("100%手工", "100%")])
def test_banned_words_caught(text, word):
    assert word in [h["word"] for h in copymod.check(text)]


def test_allowed_words_not_flagged():
    assert copymod.check("最后一碗面卖完就收摊，最近天冷") == []


def test_default_copy_is_clean():
    c = copymod.default_copy(db.shop(), db.menu())
    cc = copymod.check_copy(c)
    assert cc["total"] == 0 and cc["title_ok"]


def test_api_upload_zip_and_blocking():
    from fastapi.testclient import TestClient
    from PIL import Image
    from shop.app import create_app
    c = TestClient(create_app())
    assert c.get("/api/admin/posters/state").status_code == 401
    c.post("/api/auth/login", json={"password": "1234"})
    st = c.get("/api/admin/posters/state").json()
    assert {s["slot"] for s in st["slots"]} == set(build.SLOTS)
    # owner photo replaces the AI image for that slot
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1200), (180, 120, 60)).save(buf, "JPEG")
    r = c.post("/api/admin/posters/slot/storefront", files={"file": ("a.jpg", buf.getvalue(), "image/jpeg")})
    assert r.status_code == 200
    assert not [s for s in c.get("/api/admin/posters/state").json()["slots"] if s["slot"] == "storefront"][0]["ai"]
    # an AI-labelled picture can't be passed off as the owner's photo
    m = aigc.meta("x", "y")
    aigc.save_jpeg(Image.new("RGB", (900, 900)), Path(TMP) / "ai.jpg", m)
    r = c.post("/api/admin/posters/slot/hero", files={"file": ("ai.jpg", (Path(TMP) / "ai.jpg").read_bytes(), "image/jpeg")})
    assert r.status_code == 400
    # copy with a superlative blocks the export
    bad = dict(st["copy"], xhs_title="全城最好吃的炸酱面")
    c.post("/api/admin/posters/copy", json=bad)
    assert c.get("/api/admin/posters/zip").status_code == 409
    c.post("/api/admin/posters/copy/reset", json={})
    z = c.get("/api/admin/posters/zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert len(names) == len(set(names))
    assert any(n.endswith("印刷_带裁切线.pdf") for n in names) and "标识自检报告.csv" in names


def test_fixed_poster_text_is_clean():
    shop, menu = db.shop(), db.menu()
    docs = [build.poster_signature(shop, menu), build.poster_order(shop, menu), build.menu_board(shop, menu)]
    docs += build.social_pages(shop, menu)
    for d in docs:
        for t in d.texts:
            assert copymod.check(t["text"]) == [], (d.name, t["text"])
