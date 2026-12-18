"""#29 自测：python -m pytest orders/29-print-files/tests -q"""
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))

from fengniao import prepress  # noqa: E402


def row(**kw):
    base = {"item_no": "YLB-01", "name": "易拉宝", "w": 800, "h": 2000, "material": "PP 背胶写真 + 铝合金易拉宝架", "qty": 2}
    return prepress.normalize_row({**base, **kw})


def img(w, h, color=(30, 80, 200)):
    im = Image.new("RGB", (w, h), color)
    im.putpixel((0, 0), (255, 0, 0))
    return im


# ---------- 尺寸表与命名 ----------
def test_defaults_by_process():
    assert row()["process"] == "写真" and row()["bleed"] == 3
    assert row(material="550g 喷绘布", w=6000, h=3000)["bleed"] == 50
    assert row(material="300g 铜版纸", w=90, h=130)["process"] == "印刷"


def test_file_name_pattern():
    r = row()
    assert r["file"] == "YLB-01_易拉宝_800x2000mm_PP背胶写真_2份.pdf"
    assert prepress.NAME_RE.match(r["file"])
    big = row(item_no="BJB-01", name="主背景板", w=12000, h=3800, material="550g 喷绘布", process="喷绘")
    assert big["file"].endswith("_1比10.pdf") and prepress.NAME_RE.match(big["file"])
    assert "/" not in row(name='a/b:c*"d')["file"].replace(".pdf", "")


@pytest.mark.parametrize("bad", [{"w": 0}, {"w": "abc"}, {"item_no": ""}, {"bleed": -1}])
def test_bad_rows_rejected(bad):
    with pytest.raises(ValueError):
        row(**bad)


def test_parse_table_synonyms_and_size_column():
    csv = "序号,编号,品名,规格,材料,份数\n1,DQ-01,吊旗,600×900,双面写真吊旗,4\n2,合计,,,,\n".encode("gb18030")
    rows = prepress.parse_table(csv, "表.csv")
    assert len(rows) == 1
    r = prepress.normalize_row(rows[0])
    assert (r["w"], r["h"], r["qty"], r["process"]) == (600, 900, 4, "写真")


def test_template_roundtrip():
    rows = prepress.parse_table(prepress.template_xlsx(), "模板.xlsx")
    assert [prepress.normalize_row(r)["item_no"] for r in rows] == ["YLB-01", "BJB-01"]


# ---------- 出血处理 ----------
def test_mirror_extend_sizes_and_pixels():
    im = img(100, 200)
    out = prepress.mirror_extend(im, 3, 6)
    assert out.size == (106, 212)
    assert out.getpixel((3, 6)) == (255, 0, 0)          # original corner
    assert out.getpixel((2, 6)) == (255, 0, 0)          # mirrored to the left
    assert out.getpixel((3, 5)) == (255, 0, 0)          # mirrored upward


def test_analyse_modes():
    r = row()
    assert prepress.analyse(r, (3150, 7874))["mode"] == "mirror"              # trim proportions
    assert prepress.analyse(r, (3173, 7898))["mode"] == "has_bleed"           # 806×2006 proportions
    a = prepress.analyse(r, (3150, 4724))                                      # 800×1200 proportions
    assert a["mode"] == "fit" and any("比例" in w for w in a["warnings"])
    low = prepress.analyse(r, (1260, 3150))                                    # 40 dpi
    assert not low["dpi_ok"] and any("不够印" in w for w in low["warnings"])


def test_cover_fit_dpi_uses_binding_axis():
    r = row()
    a = prepress.analyse(r, (3150, 4724))  # wide image: height binds -> 4724px / 2000mm
    assert abs(a["dpi"] - 4724 / 2000 * 25.4) < 0.5


# ---------- PDF 读回 ----------
def test_pdf_boxes_and_marks(tmp_path):
    r = row()
    im = img(3150, 7874)
    info = prepress.analyse(r, im.size)
    out = tmp_path / r["file"]
    prepress.make_pdf(r, im, out, info)
    v = prepress.verify(out, r)
    assert v["ok"], v
    assert v["trim_mm"] == [800.0, 2000.0] and v["bleed_mm"] == 3.0
    assert abs(v["dpi"] - 100) < 1


def test_double_sided_two_pages(tmp_path):
    r = row(item_no="ZK-01", name="桌卡", w=200, h=100, material="300g 铜版纸", double="双面", qty=44)
    im = img(2362, 1181)
    out = tmp_path / r["file"]
    pdf = prepress.make_pdf(r, im, out, prepress.analyse(r, im.size))
    assert pdf["pages"] == 2 and prepress.verify(out, r)["ok"]


def test_large_format_userunit(tmp_path):
    r = row(item_no="BJB-01", name="主背景板", w=12000, h=3800, material="550g 喷绘布", process="喷绘")
    im = img(1418, 449)  # 3 dpi is enough for the geometry check; dpi checked separately
    out = tmp_path / r["file"]
    prepress.make_pdf(r, im, out, prepress.analyse(r, im.size))
    from pypdf import PdfReader

    pg = PdfReader(str(out)).pages[0]
    assert float(pg["/UserUnit"]) == 10
    assert float(pg.mediabox.width) < 14400  # page stays under 200 inches in user space
    v = prepress.verify(out, r)
    assert v["trim_mm"] == [12000.0, 3800.0] and v["bleed_mm"] == 50.0
    assert not [c for c in v["checks"] if not c["ok"] and c["name"] != "分辨率"]


# ---------- 交付的 10 个 PDF ----------
def test_ten_deliverables_verify():
    rows = [prepress.normalize_row(r) for r in prepress.parse_table((HERE / "samples" / "尺寸表.xlsx").read_bytes(), "尺寸表.xlsx")]
    assert len(rows) == 10
    out = HERE / "output"
    for r in rows:
        f = out / r["file"]
        assert f.exists(), r["file"]
        v = prepress.verify(f, r)
        assert v["ok"], (r["file"], [c for c in v["checks"] if not c["ok"]])
    assert (out / "校验报告.html").exists() and (out / "校验报告.csv").exists()


# ---------- 网页接口 ----------
def test_upload_flow_flags_problems():
    from fastapi.testclient import TestClient

    from fengniao.server import create_app

    c = TestClient(create_app("print", 8029))
    P = HERE / "samples" / "问题示例"
    files = [("table", ("尺寸表_问题示例.xlsx", (P / "尺寸表_问题示例.xlsx").read_bytes()))]
    for n in ("YLB-01_低分辨率.jpg", "XZJ-01_比例不对.jpg", "ZK-01_正面.jpg", "ZK-01_背面.jpg"):
        files.append(("designs", (n, (P / n).read_bytes())))
    v = c.post("/api/print/upload", files=files).json()
    by = {r["item_no"]: r for r in v["rows"]}
    assert not by["YLB-01"]["analysis"]["dpi_ok"]
    assert by["XZJ-01"]["analysis"]["mode"] == "fit"
    assert by["ZK-01"]["design_file"] == "ZK-01_正面.jpg"
    j = v["job"]
    refused = c.post(f"/api/print/jobs/{j}/generate-one", json={"item_no": "YLB-01"}).json()
    assert refused["ok"] is False and "不够印" in refused["error"]
    zk = c.post(f"/api/print/jobs/{j}/generate-one", json={"item_no": "ZK-01"}).json()
    assert zk["ok"] and zk["result"]["pages"] == 2
    xz = c.post(f"/api/print/jobs/{j}/generate-one", json={"item_no": "XZJ-01"}).json()
    assert xz["ok"] and xz["result"]["trim_mm"] == [800.0, 1800.0]  # cropped to the right size, flagged above
    assert c.post(f"/api/print/jobs/{j}/finish", json={}).json()["passed"] == 2
    assert c.get(f"/api/print/jobs/{j}/zip").status_code == 200
    assert c.delete(f"/api/print/jobs/{j}").json()["ok"]
    assert c.get(f"/api/print/jobs/{j}").status_code == 404
    _ = io
