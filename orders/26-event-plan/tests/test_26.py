"""Acceptance self-checks for #26 (run: python -m pytest orders/26-event-plan/tests -q)."""
import io
import sys
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from fengniao import drawing, planner, quote_check, venue, xlsx  # noqa: E402
from fengniao.money import daxie, parse_daxie, to_fen  # noqa: E402


@pytest.mark.parametrize("y,s", [("58320", "伍万捌仟叁佰贰拾元整"), ("1000.05", "壹仟元零伍分"), ("10100", "壹万零壹佰元整"),
                                 ("12345.67", "壹万贰仟叁佰肆拾伍元陆角柒分"), ("1010000", "壹佰零壹万元整")])
def test_daxie(y, s):
    assert daxie(to_fen(y)) == s and parse_daxie(s) == to_fen(y)


def test_brief_parsing():
    b = planner.parse_brief(venue.SAMPLES["saig-hall"]["brief"])
    assert (b["guests"], b["type"], b["title"], b["date"], b["budget_fen"]) == (150, "ceremony", "2026 江岸 AI 创新大赛开幕式", "12月20日", 8000000)
    assert {"signin", "photowall", "tea", "carpet"} <= set(b["needs"]) and not b["questions"]
    b = planner.parse_brief("办个活动")
    assert b["questions"] and b["guests"] == 100  # asks, and still produces a plan with defaults


@pytest.mark.parametrize("vid", list(venue.SAMPLES))
def test_sample_venues_all_checks_pass(vid):
    v = venue.SAMPLES[vid]
    r = planner.make_plan(v, planner.parse_brief(v["brief"]))
    assert all(c["ok"] for c in r["checks"]), [c for c in r["checks"] if not c["ok"]]
    assert r["stats"]["seats"] >= r["stats"]["guests"]
    kinds = {p["kind"] for p in r["points"]}
    assert {"stage", "backdrop", "signwall", "desk", "rollup"} <= kinds


@pytest.mark.parametrize("vid", list(venue.SAMPLES))
def test_floor_plan_image_read_back(vid):
    v = venue.SAMPLES[vid]
    det = venue.detect_plan(venue.png_bytes(venue.draw_plan(v)), v["width"])["venue"]
    assert (det["width"], det["depth"]) == (v["width"], v["depth"])
    assert sorted((c["x"], c["y"]) for c in det["columns"]) == sorted((c["x"], c["y"]) for c in v["columns"])
    assert sorted((d["wall"], d["offset"], d["width"]) for d in det["doors"]) == sorted((d["wall"], d["offset"], d["width"]) for d in v["doors"])


def test_floor_plan_read_back_survives_jpeg_and_scale():
    from PIL import Image

    v = venue.SAMPLES["saig-hall"]
    img = venue.draw_plan(v, px_per_m=31)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=55)
    det = venue.detect_plan(buf.getvalue(), v["width"])["venue"]
    assert abs(det["depth"] - v["depth"]) <= 150 and len(det["columns"]) == 4 and len(det["doors"]) == 3
    _ = Image


@pytest.mark.parametrize("vid", list(venue.SAMPLES))
def test_quote_has_no_arithmetic_error_by_27_checker(vid):
    v = venue.SAMPLES[vid]
    b = planner.parse_brief(v["brief"])
    p = {"venue": v, "brief": b, **planner.make_plan(v, b)}
    q = p["quote"]
    assert sum(l["amount_fen"] for l in q["lines"]) == q["subtotal_fen"]
    assert q["total_fen"] == q["pretax_fen"] + q["tax_fen"] and parse_daxie(q["total_daxie"]) == q["total_fen"]
    _, res = quote_check.run(xlsx.quote_xlsx(p), "q.xlsx", quote_check.points_from_project(p))
    assert res["counts"]["error"] == 0, res["issues"]


def test_plan_outputs_in_mm():
    v = venue.SAMPLES["saig-hall"]
    b = planner.parse_brief(v["brief"])
    p = {"venue": v, "brief": b, **planner.make_plan(v, b)}
    svg = drawing.svg(p)
    assert "data-code=\"A01\"" in svg and "30,000" in svg
    dxf = drawing.dxf(p)
    assert "AC1009" in dxf and "COLUMN" in dxf and "\\U+" in dxf  # Chinese labels as CAD unicode escapes
    xs = [float(x) for x in dxf.split("\n10\n")[1:] for x in [x.split("\n")[0]]]
    assert min(xs) >= -2000 and max(xs) <= v["width"] + 2000


def test_api_create_move_and_package():
    from fastapi.testclient import TestClient

    from fengniao.server import create_app

    c = TestClient(create_app())
    p = c.post("/api/projects", json={"venue": "riverside-hall", "text": venue.SAMPLES["riverside-hall"]["brief"]}).json()
    pid = p["id"]
    try:
        pt = next(x for x in p["points"] if x["kind"] == "signwall")
        door = next(d for d in p["venue"]["doors"] if d.get("main"))
        # drag the photo wall into the main entrance: the check must fail and name it
        x, y = (p["venue"]["width"] - 300, door["offset"]) if door["wall"] == "E" else (door["offset"], p["venue"]["depth"] - 300)
        q = c.put(f"/api/projects/{pid}/points", json={"points": [{"code": pt["code"], "x": x, "y": y}]}).json()
        assert any(not ch["ok"] and pt["code"] in ch["codes"] for ch in q["checks"])
        q = c.put(f"/api/projects/{pid}/points", json={"points": [{"code": pt["code"], "x": pt["x"], "y": pt["y"]}]}).json()
        assert all(ch["ok"] for ch in q["checks"])
        z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/projects/{pid}/package.zip").content))
        names = z.namelist()
        for must in ("01_方案书.pdf", "02_点位图.png", "02_点位图（CAD可编辑）.dxf", "04_物料清单.xlsx", "05_报价单.xlsx"):
            assert must in names
        assert sum(n.startswith("06_物料画面初稿/") for n in names) >= 8
    finally:
        c.delete(f"/api/projects/{pid}")


def test_saved_render_is_marked():
    """Red line: every render gets the 「效果示意」 mark, even if the browser did not draw one."""
    import base64

    import numpy as np
    from fastapi.testclient import TestClient
    from PIL import Image

    from fengniao.server import create_app

    c = TestClient(create_app())
    pid = c.post("/api/projects", json={"venue": "saig-hall", "text": "开幕式 80 人"}).json()["id"]
    try:
        buf = io.BytesIO()
        Image.new("RGB", (640, 360), (40, 40, 40)).save(buf, "PNG")
        r = c.post(f"/api/projects/{pid}/renders", json={"name": "t", "data": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}).json()
        img = np.array(Image.open(io.BytesIO(c.get(f"/api/projects/{pid}/renders/{r['file']}").content)).convert("L"))
        assert img[8:40, 8:300].max() > 200  # white label text in the top-left corner
    finally:
        c.delete(f"/api/projects/{pid}")


def test_one_sentence_adjust_preview_apply_undo():
    """一句话改方案：预览不落盘；确认后点位/座位/金额按说的改；撤销恢复原方案，打卡等现场数据不丢。"""
    from fastapi.testclient import TestClient

    from fengniao.server import create_app

    c = TestClient(create_app())
    p = c.post("/api/projects", json={"venue": "saig-hall", "text": "12月20日开幕式 100 人，主色科技蓝，需要签到和拍照墙"}).json()
    pid = p["id"]
    try:
        t = "增加两个易拉宝，拍照墙往右挪1米"
        pv = c.post(f"/api/projects/{pid}/adjust", json={"text": t}).json()
        assert pv["changed"] and not pv["unknown"] and pv["after"]["points"] == pv["before"]["points"] + 2
        assert pv["delta_fen"] > 0 and any("拍照墙" in m for m in pv["diff"]["moved"])
        assert len(c.get(f"/api/projects/{pid}").json()["points"]) == len(p["points"])  # 预览不保存
        r = c.post(f"/api/projects/{pid}/adjust", json={"text": t, "apply": True}).json()
        assert len(r["project"]["points"]) == len(p["points"]) + 2 and r["undo_n"] == 1
        r = c.post(f"/api/projects/{pid}/adjust", json={"text": "改成120人，不要红毯", "apply": True}).json()
        q = r["project"]
        assert q["stats"]["guests"] == 120 and q["stats"]["seats"] >= 120 and not any(x["kind"] == "carpet" for x in q["points"])
        assert c.post(f"/api/projects/{pid}/adjust", json={"text": "今天天气不错", "apply": True}).status_code == 400
        u = c.post(f"/api/projects/{pid}/undo").json()
        assert u["project"]["stats"]["guests"] == 100 and len(u["project"]["points"]) == len(p["points"]) + 2
        u = c.post(f"/api/projects/{pid}/undo").json()
        assert len(u["project"]["points"]) == len(p["points"]) and u["undo_n"] == 0
        assert c.post(f"/api/projects/{pid}/undo").status_code == 400
    finally:
        c.delete(f"/api/projects/{pid}")
