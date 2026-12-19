"""Acceptance self-checks for #22 (run: python -m pytest orders/22-pattern-studio/tests -q)."""
import base64
import csv
import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

from PIL import Image, ImageDraw  # noqa: E402

from studio import aiimg, job, prepress, themes  # noqa: E402

SPEC = {p.key: p for p in prepress.PRODUCTS}


def synth_photo() -> bytes:
    """Programmatic test 'photo' (no third-party image)."""
    rng = np.random.default_rng(3)
    im = Image.new("RGB", (1000, 750), (215, 190, 160))
    d = ImageDraw.Draw(im)
    d.rectangle((200, 220, 800, 700), fill=(150, 70, 60))
    for r in range(3):
        for c in range(6):
            x, y = 240 + c * 95, 260 + r * 140
            d.rectangle((x, y + 30, x + 50, y + 110), fill=(235, 228, 215))
            d.pieslice((x, y + 5, x + 50, y + 55), 180, 360, fill=(235, 228, 215))
    a = np.clip(np.asarray(im, float) + rng.normal(0, 7, (750, 1000, 3)), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "JPEG", quality=90)
    return buf.getvalue()


@pytest.fixture(scope="session")
def jobs(tmp_path_factory):
    d = tmp_path_factory.mktemp("data22")
    job.DATA, job.JOBS, job.DB = d, d / "jobs", d / "jobs.sqlite"
    fake_ai = Image.fromarray(np.uint8(np.indices((512, 512)).sum(0) % 64 * 4)).convert("RGB")
    return {
        "theme": job.run("巴公房子"),
        "custom": job.run("吉庆街夜市"),
        "photo": job.run("黎黄陂路", mode="photo", photo_bytes=synth_photo(), photo_name="mine.jpg", photo_author="测试者"),
        "ai": job.run("汉口东正教堂", mode="ai", ai_image=fake_ai, ai_prompt="test prompt", ai_model="mock-model"),
    }


def pdfs(j):
    for s in j["sets"]:
        for p in s["products"]:
            yield s, p, job.JOBS / j["id"] / "pdf" / p["pdf"]


# ---------- 3 种产品尺寸正确带出血 ----------
@pytest.mark.parametrize("kind", ["theme", "custom", "photo", "ai"])
def test_nine_pdfs_sizes_bleed_boxes(jobs, kind):
    j = jobs[kind]
    got = list(pdfs(j))
    assert len(got) == 9 and len(j["sets"]) == 3
    for _, p, f in got:
        sp = SPEC[p["key"]]
        v = prepress.verify_pdf(f, sp, expect_ai=j["ai"])  # independent re-read of the file on disk
        assert v["trim_mm"] == [sp.width_mm, sp.height_mm], f.name
        assert v["bleed_margins_mm"] == [sp.bleed_mm] * 4, f.name
        assert v["media_mm"][0] > sp.width_mm + 2 * sp.bleed_mm + 2 * 8
        assert v["all_passed"], (f.name, v["checks"])
        assert v["pages"] == 1


def test_expected_bleed_values():
    assert (SPEC["postcard"].width_mm, SPEC["postcard"].height_mm, SPEC["postcard"].bleed_mm) == (148, 100, 3)
    assert (SPEC["tote"].width_mm, SPEC["tote"].height_mm, SPEC["tote"].bleed_mm) == (240, 280, 5)
    assert (SPEC["magnet"].width_mm, SPEC["magnet"].height_mm, SPEC["magnet"].bleed_mm) == (70, 50, 3)


def test_vector_small_fonts_embedded(jobs):
    for kind in ("theme", "photo"):
        for _, p, f in pdfs(jobs[kind]):
            v = p["verify"]
            assert v["vector_only"] and v["min_raster_dpi"] is None  # no raster at all → resolution-independent
            assert v["fonts_not_embedded"] == [] and v["fonts_embedded"]
            assert f.stat().st_size < 400 * 1024, (f.name, f.stat().st_size)


def test_magnet_has_cutcontour_overprint(jobs):
    for _, p, f in pdfs(jobs["theme"]):
        raw = f.read_bytes()
        assert (b"/CutContour" in raw) == (p["key"] == "magnet")


def test_verifier_catches_wrong_size_and_low_dpi(jobs, tmp_path):
    _, p, f = next(pdfs(jobs["theme"]))  # a postcard
    v = prepress.verify_pdf(f, SPEC["tote"])
    assert not v["checks"]["成品尺寸"] and not v["all_passed"]
    # a raster placed at ~72 dpi must fail the ≥300 dpi check
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    g = prepress.geometry(SPEC["postcard"])
    out = tmp_path / "lowres.pdf"
    c = canvas.Canvas(str(out), pagesize=(g["media"][2] * prepress.PT, g["media"][3] * prepress.PT))
    c.setBleedBox(tuple(v * prepress.PT for v in g["bleed"]))
    c.setTrimBox(tuple(v * prepress.PT for v in g["trim"]))
    bx0, by0, bx1, by1 = g["bleed"]
    c.drawImage(ImageReader(Image.new("RGB", (437, 300), "red")), bx0 * prepress.PT, by0 * prepress.PT,
                (bx1 - bx0) * prepress.PT, (by1 - by0) * prepress.PT)
    c.save()
    v2 = prepress.verify_pdf(out, SPEC["postcard"])
    assert v2["min_raster_dpi"] < 100 and not v2["checks"]["≥300dpi"]


# ---------- AI 标识：显式 + 隐式，回读 ----------
def test_ai_metadata_read_back(jobs):
    from moyi.aigc import read_any

    j = jobs["ai"]
    assert j["ai"]
    for _, p, f in pdfs(j):
        m = read_any(f)
        assert m["has_implicit_mark"] and m["gb45438_compliant"], f.name
        for sub, name in (("preview", p["preview"]), ("mockup", p["mockup"])):
            assert read_any(job.JOBS / j["id"] / sub / name)["has_implicit_mark"], name
    src = job.JOBS / j["id"] / "src" / "AI参考图（已标识）.png"
    assert read_any(src)["has_implicit_mark"]
    # explicit label is drawn into the artwork itself (vector text in every AI design)
    svg = (job.JOBS / j["id"] / "svg" / j["sets"][0]["products"][0]["svg"]).read_text("utf-8")
    assert "AI生成" in svg
    # non-AI jobs carry no AIGC record
    for _, _, f in pdfs(jobs["theme"]):
        assert not read_any(f)["has_implicit_mark"]


def test_ai_endpoint_roundtrip(monkeypatch):
    """OpenAI-compatible /v1/images/generations with b64_json, served locally."""
    png = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, 30)).save(png, "PNG")
    body = json.dumps({"data": [{"b64_json": base64.b64encode(png.getvalue()).decode()}]}).encode()
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"], seen["auth"] = self.path, self.headers.get("Authorization")
            seen["req"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("IMAGE_API_BASE", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("IMAGE_API_KEY", "k")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    assert aiimg.available()
    prompt = aiimg.prompt_for(themes.resolve("巴公房子"))
    assert "do NOT depict" in prompt
    im = aiimg.generate(prompt)
    srv.shutdown()
    assert im.size == (64, 64) and seen["path"] == "/v1/images/generations" and seen["auth"] == "Bearer k"


# ---------- 印刷稿嵌入的字体与素材来源表一致 ----------
@pytest.mark.parametrize("kind", ["theme", "custom", "photo", "ai"])
def test_print_files_embed_only_the_font_listed_in_the_source_table(jobs, kind):
    """来源表只登记一款字体，印刷稿里就只能嵌入这一款：图案文字不能另用一款没登记的系统字体。"""
    j = jobs[kind]
    rows = list(csv.DictReader(io.StringIO((job.JOBS / j["id"] / "素材来源表.csv").read_text("utf-8-sig"))))
    listed = [r["素材名称"] for r in rows if r["类型"] == "字体"]
    assert len(listed) == 1
    for _, p, _f in pdfs(j):
        names = {n.lstrip("/").split("+")[-1] for n in p["verify"]["fonts_embedded"]}
        assert len(names) == 1, (p["pdf"], names)
        if "NotoSansSC-Regular" in listed[0]:  # 随仓库的开源字体（fonts/，SIL OFL 1.1）
            assert names == {"NotoSansSC-Regular"}, (p["pdf"], names)


# ---------- 素材来源表完整 ----------
@pytest.mark.parametrize("kind", ["theme", "custom", "photo", "ai"])
def test_source_table_complete(jobs, kind):
    from openpyxl import load_workbook

    j = jobs[kind]
    d = job.JOBS / j["id"]
    rows = list(csv.DictReader(io.StringIO((d / "素材来源表.csv").read_text("utf-8-sig"))))
    assert rows and list(rows[0].keys()) == job.SOURCE_COLS
    for r in rows:
        for k in job.REQUIRED:
            assert r[k].strip(), (r["编号"], k)
    types = {r["类型"] for r in rows}
    assert "字体" in types and sum("矢量图形" in t for t in types) >= 1
    assert sum("矢量母版" in r["素材名称"] for r in rows) == 3
    # every design asset hash matches the shipped SVG master
    for s in j["sets"]:
        sha = job.sha256_file(d / "svg" / s["products"][0]["svg"])
        assert any(r["SHA256"] == sha for r in rows)
    if kind == "photo":
        r = next(r for r in rows if r["类型"].startswith("照片"))
        assert r["作者/权利人"] == "测试者" and r["AI生成"] == "否"
        assert r["SHA256"] == job.sha256_bytes(synth_photo())
    if kind == "ai":
        assert any(r["AI生成"].startswith("是") and "mock-model" in r["来源/出处"] for r in rows)
    wb = load_workbook(d / "素材来源表.xlsx")
    assert wb.sheetnames == ["素材来源表", "输出文件", "印厂规格单"]
    assert wb["输出文件"].max_row == 10 and wb["印厂规格单"].max_row == 10
    assert j["source_check"]["complete"]


def test_facts_only_from_kb(jobs):
    kbf = themes.kb()["facts"]
    j = jobs["theme"]
    assert j["facts"] and all(f["zh"] == kbf[f["id"]]["zh"] and f["sources"] for f in j["facts"])
    assert jobs["custom"]["facts"] == [] and not jobs["custom"]["theme_known"]
    for p in themes.PRESETS:  # printed year labels literally appear in the cited KB fact
        if p.get("year"):
            y, fid = p["year"]
            assert y in kbf[fid]["zh"]
    svg = "".join((job.JOBS / jobs["custom"]["id"] / "svg" / pp["svg"]).read_text("utf-8")
                  for s in jobs["custom"]["sets"] for pp in s["products"])
    assert not any(ch.isdigit() for ch in svg.split("<text")[1:][0][:0])  # (structure sanity)
    import re

    texts = re.findall(r">([^<]+)</text>", svg)
    assert not any(re.search(r"1[89]\d\d|20\d\d", t) for t in texts), "unknown theme must not print years"


def test_stylized_label_on_every_large_design(jobs):
    for kind in ("theme", "custom", "photo"):
        j = jobs[kind]
        for s in j["sets"]:
            for p in s["products"]:
                if p["key"] == "magnet":
                    continue
                svg = (job.JOBS / j["id"] / "svg" / p["svg"]).read_text("utf-8")
                assert "风格化纹样，非建筑测绘" in svg, p["svg"]


# ---------- 打样包与历史 ----------
def test_zip_pack_contents(jobs):
    j = jobs["theme"]
    z = zipfile.ZipFile(job.JOBS / j["id"] / job.zip_name(j))
    names = z.namelist()
    assert sum(n.startswith("印刷稿/") and n.endswith(".pdf") for n in names) == 9
    assert sum(n.startswith("样机/") for n in names) == 9
    assert sum(n.startswith("矢量源文件/") for n in names) == 9
    for n in ("素材来源表.csv", "素材来源表.xlsx", "印厂规格单.pdf", "说明.txt", "印前校验报告.json", "LICENSE-37chengshan-MIT.txt"):
        assert n in names
    rep = json.loads(z.read("印前校验报告.json"))
    assert len(rep) == 9 and all(r["all_passed"] for r in rep)
    assert "出血 3 mm" in z.read("说明.txt").decode("utf-8")
    assert (job.JOBS / j["id"] / job.zip_name(j)).stat().st_size < 15 * 1024 * 1024


def test_history_sqlite(jobs):
    h = job.history(10)
    assert {x["id"] for x in h} >= {jobs[k]["id"] for k in jobs}
    assert all(x["n_pdf"] == 9 for x in h)


def test_photo_requires_declaration():
    import importlib.util

    from fastapi import HTTPException

    spec = importlib.util.spec_from_file_location("app22", HERE / "backend" / "app.py")
    app22 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app22)
    with pytest.raises(HTTPException) as e:
        app22.generate(theme="巴公房子", mode="photo", declare="", author="", shot_date="", photo=None)
    assert "声明" in e.value.detail
