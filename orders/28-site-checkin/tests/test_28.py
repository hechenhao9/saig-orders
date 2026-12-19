"""#28 self-checks: photo verdicts, status rules, progress table, access token, QR sheet.
Run: python -m pytest orders/28-site-checkin/tests -q"""
import io
import random
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE))

import evaluate as ev  # noqa: E402
from fengniao import site_check as sc  # noqa: E402
from fengniao import store  # noqa: E402

PID = "demo-saig-hall"


@pytest.fixture(scope="module")
def designs():
    store.ensure_samples()
    ds = ev.designs(PID)
    return {k: (v["path"], cv2.imread(str(v["path"]))) for k, v in ds.items()}


def refs(ds):
    return {k: v[0] for k, v in ds.items()}


def label_of(ds, word):
    return next(k for k in ds if word in k)


# ---------- photo checks ----------
def test_quality_flags_blur_and_dark(designs):
    img = designs[label_of(designs, "背景板")][1]
    rnd = random.Random(1)
    sharp = ev.compose(img, rnd, blur=0)
    assert sc.quality(sharp)["ok"]
    assert "照片模糊" in sc.quality(cv2.GaussianBlur(sharp, (0, 0), 7))["problems"]
    assert "太暗" in sc.quality((sharp * 0.08).astype(np.uint8))["problems"]


@pytest.mark.parametrize("seed", [3, 4])
def test_right_design_is_ok(designs, seed):
    lab = label_of(designs, "易拉宝")
    photo = ev.compose(designs[lab][1], random.Random(seed))
    r = sc.check_photo(photo, (lab, designs[lab][0]), refs(designs))
    assert r["verdict"] == sc.OK, r["message"]
    assert r["compare"]["structure"] > 0.9


def test_wrong_material_is_named(designs):
    own, other = label_of(designs, "易拉宝"), label_of(designs, "门型展架")
    photo = ev.compose(designs[other][1], random.Random(5))
    r = sc.check_photo(photo, (own, designs[own][0]), refs(designs))
    assert r["verdict"] == sc.WRONG
    assert other in r["message"]


def test_wrong_colour_is_caught(designs):
    lab = label_of(designs, "指引牌")
    photo = ev.compose(ev.hue_shift(designs[lab][1], 150), random.Random(6))
    r = sc.check_photo(photo, (lab, designs[lab][0]), refs(designs))
    assert r["verdict"] == sc.COLOR_BAD


def test_nothing_installed(designs):
    lab = label_of(designs, "背景板")
    photo = ev.compose(None, random.Random(8), blur=0)
    r = sc.check_photo(photo, (lab, designs[lab][0]), refs(designs))
    assert r["verdict"] in (sc.CONTENT_BAD, sc.RETAKE)
    assert r["verdict"] != sc.OK


def test_unprinted_point_is_archived(designs):
    photo = ev.compose(None, random.Random(9), blur=0)
    r = sc.check_photo(photo, None, refs(designs))
    assert r["verdict"] in (sc.ARCHIVE, sc.RETAKE)


# ---------- status rules and progress table ----------
def fake_project():
    pts = [{"code": c, "name": n, "zone": z, "kind": k, "x": 1000 * i, "y": 1000, "w": 800, "d": 400, "rot": 0, "face": f, "layer": "floor"}
           for i, (c, n, z, k, f) in enumerate([("A01", "主背景板", "舞台区", "backdrop", [6000, 3000]), ("A02", "舞台", "舞台区", "stage", None),
                                                ("C01", "签到台", "签到区", "desk", None), ("D01", "易拉宝", "签到区", "rollup", [800, 2000])])]
    return {"points": pts, "checkins": [], "site": {}}


def ck(p, code, verdict, ts):
    p["checkins"].append({"code": code, "verdict": verdict, "ts": ts, "message": verdict, "worker": "w"})


def test_status_rules():
    p = fake_project()
    assert sc.point_status(p, "A01")["status"] == "未开始"
    ck(p, "A01", sc.RETAKE, 1)
    assert sc.point_status(p, "A01")["status"] == "未开始"  # a retake does not count
    ck(p, "A01", sc.WRONG, 2)
    assert sc.point_status(p, "A01")["status"] == "不符待整改"
    ck(p, "A01", sc.OK, 3)
    assert sc.point_status(p, "A01")["status"] == "已完成"  # fixed and re-shot
    ck(p, "A02", sc.ARCHIVE, 4)
    assert sc.point_status(p, "A02")["status"] == "待确认"
    p["site"]["overrides"] = {"A02": {"action": "confirm", "note": "", "ts": 5}}
    assert sc.point_status(p, "A02")["status"] == "已完成"
    p["site"]["overrides"]["A01"] = {"action": "reject", "note": "起翘", "ts": 6}
    st = sc.point_status(p, "A01")
    assert st["status"] == "不符待整改" and "起翘" in st["reason"]
    ck(p, "A01", sc.OK, 7)  # a newer photo after the rejection wins
    assert sc.point_status(p, "A01")["status"] == "已完成"


def test_progress_table_counts_and_missing():
    p = fake_project()
    ck(p, "A01", sc.OK, 1)
    ck(p, "C01", sc.ARCHIVE, 2)
    pr = sc.progress(p)
    assert pr["counts"] == {"已完成": 1, "待确认": 1, "不符待整改": 0, "未开始": 2, "缺项": 0}
    assert pr["rate"] == 25.0
    assert sum(g["total"] for g in pr["groups"]) == 4
    stage = next(g for g in pr["groups"] if g["zone"] == "舞台区")
    assert (stage["已完成"], stage["未开始"], stage["team"]) == (1, 1, "搭建一队")
    p["site"]["cutoff"] = time.time()
    assert sc.progress(p)["counts"]["缺项"] == 2
    p["site"]["cutoff"] = None
    p["site"]["deadline"] = "2000-01-01T08:00"
    assert sc.progress(p)["counts"]["缺项"] == 2
    p["site"]["deadline"] = "2999-01-01T08:00"
    assert sc.progress(p)["counts"]["缺项"] == 0
    p["site"]["teams"] = {"签到区": "外包A"}
    assert {g["team"] for g in sc.progress(p)["groups"] if g["zone"] == "签到区"} == {"外包A"}


# ---------- API: check-in flow, token, outputs ----------
@pytest.fixture(scope="module")
def api():
    from fastapi.testclient import TestClient

    from fengniao import planner, venue
    from fengniao.server import create_app

    pid = "test28-" + str(int(time.time()))
    v = venue.SAMPLES["riverside-hall"]
    store.create({k: v[k] for k in ("id", "name", "width", "depth", "height", "doors", "columns")}, planner.parse_brief(v["brief"]), pid=pid)
    app = create_app("site", 8028)
    yield TestClient(app), TestClient(app, client=("192.168.1.50", 50000)), pid
    shutil.rmtree(store.pdir(pid), ignore_errors=True)


def jpg(img):
    return cv2.imencode(".jpg", img)[1].tobytes()


def test_checkin_flow(api):
    local, _, pid = api
    p = store.load(pid)
    ds = {sc.design_label(it): it for it in __import__("fengniao.art", fromlist=["x"]).print_items(p) if it["points"]}
    lab = next(k for k in ds if "背景板" in k)
    code = ds[lab]["points"][0]
    img = cv2.imread(str(store.art_file(pid, ds[lab]["item_no"], 1200)))
    r = local.post(f"/api/site/{pid}/checkin", data={"code": code, "worker": "王师傅"},
                   files={"file": ("a.jpg", jpg(ev.compose(img, random.Random(11))), "image/jpeg")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["verdict"] == sc.OK and d["status"] == "已完成"
    assert (store.pdir(pid) / "photos" / Path(d["photo"].split("?")[0]).name).exists()  # stays inside the project folder
    st = local.get(f"/api/site/{pid}/state").json()
    assert st["progress"]["counts"]["已完成"] == 1
    hist = local.get(f"/api/site/{pid}/point/{code}").json()["history"]
    assert len(hist) == 1 and hist[0]["worker"] == "王师傅"
    xl = local.get(f"/api/site/{pid}/progress.xlsx")
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(xl.content))["点位明细"]
    rows = {r[0]: r[4] for r in ws.iter_rows(min_row=2, values_only=True)}
    assert rows[code] == "已完成" and len(rows) == len(st["progress"]["points"])
    assert local.get(f"/api/site/{pid}/report.png").headers["content-type"] == "image/png"


def test_phone_needs_token(api):
    local, phone, pid = api
    tok = store.load(pid)["site_token"]
    assert phone.get(f"/api/site/{pid}/state").status_code == 403
    assert phone.get(f"/api/site/{pid}/state?k=wrong").status_code == 403
    assert phone.get(f"/api/site/{pid}/state?k={tok}").status_code == 200
    r = phone.post(f"/api/site/{pid}/checkin", data={"code": "A01", "worker": "x"}, files={"file": ("a.jpg", jpg(np.zeros((50, 50, 3), np.uint8)), "image/jpeg")})
    assert r.status_code == 403
    # read-only share link cannot change anything
    assert phone.post(f"/api/site/{pid}/override?k={tok}&ro=1", json={"code": "A01", "action": "confirm"}).status_code == 403
    assert phone.post(f"/api/site/{pid}/reset?k={tok}").status_code == 403  # clearing is this computer only


def test_qr_sheet_decodes_to_point(api):
    import pypdfium2 as pdfium

    local, _, pid = api
    pdf = local.get(f"/api/site/{pid}/qrcodes.pdf").content
    doc = pdfium.PdfDocument(pdf)
    n = len(store.load(pid)["points"])
    assert len(doc) == -(-n // 12)
    page = np.array(doc[0].render(scale=3).to_pil().convert("RGB"))
    h, w = page.shape[:2]
    cell = page[int(h * 0.06):int(h * 0.3), int(w * 0.03):int(w * 0.35)]  # first sticker
    text, *_ = cv2.QRCodeDetector().detectAndDecode(cell)
    assert f"/m?p={pid}&k=" in text and text.endswith("&pt=" + sorted(p["code"] for p in store.load(pid)["points"])[0])


def test_ai_second_opinion_never_blocks_the_checkin(api, monkeypatch):
    """看图大模型再慢，打卡也立即返回本地核验结论；意见写好后由后台线程补进同一条记录。"""
    import threading

    from fengniao import routes_site as rs

    gate = threading.Event()

    def slow_review(img, q, design, res):          # 模拟一个迟迟不回的看图模型
        gate.wait(10)
        return {"model": "mock-vision", "summary": "已安装，与设计一致"}

    monkeypatch.setattr(rs, "_vision_on", lambda: True)
    monkeypatch.setattr(rs, "_ai_review", slow_review)
    local, _, pid = api
    p = store.load(pid)
    ds = {sc.design_label(it): it for it in __import__("fengniao.art", fromlist=["x"]).print_items(p) if it["points"]}
    lab = next(k for k in ds if "背景板" not in k)
    code = ds[lab]["points"][-1]
    img = cv2.imread(str(store.art_file(pid, ds[lab]["item_no"], 1200)))
    r = local.post(f"/api/site/{pid}/checkin", data={"code": code, "worker": "李师傅"},
                   files={"file": ("b.jpg", jpg(ev.compose(img, random.Random(5))), "image/jpeg")})
    assert r.status_code == 200, r.text            # 模型还卡着（gate 没放开），请求已经返回
    d = r.json()
    assert d["verdict"] and d["ai"] is None and d["ai_pending"] is True

    def record():
        return next(c for c in store.load(pid)["checkins"] if c["id"] == d["id"])

    assert record()["ai_pending"] is True          # 本地结论已经落库
    gate.set()
    for _ in range(100):
        if not record()["ai_pending"]:
            break
        time.sleep(0.05)
    rec = record()
    assert rec["ai_pending"] is False and rec["ai"]["summary"] == "已安装，与设计一致"
    assert rec["verdict"] == d["verdict"]          # 大模型意见不改本地结论
