"""#10 board logic: review state machine, append-only audit chain, report, ingest, pairing guard."""
import base64
import io
import sqlite3
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

from saig import db  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "SNAP", tmp_path / "snapshots")
    monkeypatch.setattr(db, "DB", tmp_path / "t.db")
    import importlib

    import board
    importlib.reload(board)
    import app as appmod
    importlib.reload(appmod)
    monkeypatch.setattr(appmod, "REPORTS", tmp_path / "reports")
    from fastapi.testclient import TestClient
    return TestClient(appmod.app), appmod


def _alert(**kw):
    a = dict(order_no="03", kind="疑似倒地", camera="广场东侧", level=3, title="疑似有人倒地", detail={}, snapshots=[])
    a.update(kw)
    return db.add_alert(**a)


def test_state_has_cameras_and_alert(client):
    c, _ = client
    aid = _alert()
    s = c.get("/api/state").json()
    assert any(a["id"] == aid for a in s["alerts"])
    cam = next(x for x in s["cameras"] if x["name"] == "广场东侧")
    assert cam["pending"] == 1 and cam["max_level"] == 3
    assert s["counts"]["待复核"] == 1


def test_unknown_camera_gets_a_map_slot(client):
    c, _ = client
    _alert(camera="新接入相机A")
    cams = c.get("/api/state").json()["cameras"]
    assert any(x["name"] == "新接入相机A" and x["location"] == "未标定点位" for x in cams)


def test_review_flow_and_rules(client):
    c, _ = client
    aid = _alert()
    # cannot dispose before confirming; actor required; disposal needs a record
    assert c.post(f"/api/alert/{aid}/action", json={"to": "已处置", "note": "x", "actor": "张"}).status_code == 400
    assert c.post(f"/api/alert/{aid}/action", json={"to": "确认", "actor": ""}).status_code == 400
    assert c.post(f"/api/alert/{aid}/action", json={"to": "确认", "actor": "张警官", "note": "属实"}).status_code == 200
    assert c.post(f"/api/alert/{aid}/action", json={"to": "已处置", "actor": "张警官"}).status_code == 400
    assert c.post(f"/api/alert/{aid}/action", json={"to": "已处置", "actor": "张警官", "note": "已送医"}).status_code == 200
    d = c.get(f"/api/alert/{aid}").json()
    assert d["status"] == "已处置" and d["next"] == []
    steps = [(r["from_status"], r["to_status"], r["actor"]) for r in d["audit"]]
    assert steps == [(None, "待复核", "#03 系统"), ("待复核", "确认", "张警官"), ("确认", "已处置", "张警官")]
    assert d["audit"][2]["note"] == "已送医"
    # finished: no more changes
    assert c.post(f"/api/alert/{aid}/action", json={"to": "待复核", "actor": "李", "note": "?"}).status_code == 400


def test_false_alarm_can_be_sent_back_with_reason(client):
    c, _ = client
    aid = _alert()
    c.post(f"/api/alert/{aid}/action", json={"to": "误报", "actor": "李辅警"})
    assert c.post(f"/api/alert/{aid}/action", json={"to": "待复核", "actor": "王"}).status_code == 400
    assert c.post(f"/api/alert/{aid}/action", json={"to": "待复核", "actor": "王", "note": "画面再看一遍"}).status_code == 200


def test_audit_append_only_and_tamper_detected(client):
    c, _ = client
    aid = _alert()
    c.post(f"/api/alert/{aid}/action", json={"to": "确认", "actor": "张"})
    assert c.get("/api/audit/verify").json()["ok"]
    k = db.conn()
    with pytest.raises(sqlite3.DatabaseError):
        k.execute("UPDATE audit SET note='改' WHERE id=1")
    with pytest.raises(sqlite3.DatabaseError):
        k.execute("DELETE FROM audit")
    # someone bypassing the triggers (drops them) and editing a row is still caught by the hash chain
    k.execute("DROP TRIGGER audit_no_update")
    k.execute("UPDATE audit SET actor='别人' WHERE id=2")
    k.commit()
    v = c.get("/api/audit/verify").json()
    assert not v["ok"] and v["broken_at"] == 2


def test_ingest_with_image(client):
    c, _ = client
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(buf, "JPEG")
    r = c.post("/api/ingest", json={"order_no": "06", "kind": "疑似持刀", "camera": "地铁站B口", "level": 3,
                                    "title": "疑似手持刀具", "image_b64": base64.b64encode(buf.getvalue()).decode()})
    assert r.status_code == 200
    a = c.get(f"/api/alert/{r.json()['id']}").json()
    assert a["order_no"] == "06" and len(a["snapshots"]) == 1
    assert c.get("/snap/" + a["snapshots"][0]).status_code == 200
    assert c.post("/api/ingest", json={"camera": "x"}).status_code == 400


def test_report_numbers(client):
    c, _ = client
    now = time.time()
    ids = [_alert(order_no="01", kind="大客流", camera="江滩一号门", level=2, title=f"t{i}", ts=now - 60 * i) for i in range(5)]
    for i in ids[:2]:
        db.review(i, "误报", "排队", "张")
    db.review(ids[2], "确认", "属实", "张")
    db.review(ids[2], "已处置", "疏导完毕", "张")
    r = c.get("/api/report").json()
    o = next(x for x in r["orders"] if x["order"] == "01")
    assert (o["total"], o["pending"], o["false"], o["disposed"]) == (5, 2, 2, 1)
    assert r["disposals"][0]["note"] == "疏导完毕"
    assert len(r["backlog"]) == 2 and r["audit"]["ok"]
    csv = c.get("/api/report.csv").text
    assert csv.count("\n") == 6 and "疏导完毕" in csv
    md = c.get("/api/report.md").text
    assert "# 值班日报" in md and "| #01 | 大客流 | 5 | 2 |" in md


def test_phone_needs_pair_code(client):
    c, appmod = client
    from fastapi.testclient import TestClient
    remote = TestClient(appmod.app, client=("192.168.1.23", 5000))
    assert remote.get("/api/state").status_code == 403
    assert remote.get("/api/state", headers={"x-pair": appmod.PAIR}).status_code == 200
    assert remote.get(f"/api/state?k={appmod.PAIR}").status_code == 200
    assert remote.post("/api/cameras/江滩一号门", json={"x": 1, "y": 1}, headers={"x-pair": appmod.PAIR}).status_code == 403


def test_pages_served(client):
    c, _ = client
    for p in ("/", "/m", "/screen", "/report"):
        assert c.get(p).status_code == 200


def test_manual_entry_xlsx_audit_json(client):
    c, _ = client
    r = c.post("/api/manual", data={"source": "值班电话", "camera": "广场东侧", "level": "3", "title": "有人晕倒", "actor": "张警官"})
    assert r.status_code == 200
    a = c.get(f"/api/alert/{r.json()['id']}").json()
    assert a["order_no"] == "EXT" and a["kind"] == "人工登记" and a["status"] == "待复核"
    assert c.post("/api/manual", data={"camera": "x", "title": "", "actor": "a"}).status_code == 400
    x = c.get("/api/report.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    j = c.get("/api/audit.json").json()
    assert j["verify"]["ok"] and j["rows"]
