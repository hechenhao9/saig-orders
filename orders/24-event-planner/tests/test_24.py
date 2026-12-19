"""#24 自测：python -m pytest orders/24-event-planner/tests -q"""
import json
import os
import runpy
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "common"), str(HERE)]

from ep24 import notify, planner, render  # noqa: E402
from ep24.store import CST, Store, cst_ts  # noqa: E402

DEMO = {"capacity": 3, "date": "2027-01-09", "start": "14:00", "offsets": [1440, 120], "purge_days": 7}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def mk(store, **kw):
    return store.create_event(planner.generate({**DEMO, **kw}))


def reg(store, eid, i, **kw):
    return store.register(eid, f"测试{i}", f"1390000{i:04d}", kw.pop("email", ""), "", True, now=kw.pop("now", None) or cst_ts("2026-12-20", "10:00"))


# ------------------------------------------------------------------ 策划案
@pytest.mark.parametrize("kind,cap,minutes,fee", [("walk", 20, 150, 0), ("walk", 37, 180, 30), ("salon", 60, 120, 0), ("walk", 5, 95, 0)])
def test_budget_adds_up(kind, cap, minutes, fee):
    b = planner.generate({"kind": kind, "capacity": cap, "minutes": minutes, "fee": fee})["budget"]
    for r in b["items"]:
        assert r["subtotal"] == pytest.approx(r["unit_price"] * r["qty"], abs=0.005)
    assert b["subtotal"] == pytest.approx(sum(r["subtotal"] for r in b["items"]), abs=0.005)
    assert b["contingency"] == round(b["subtotal"] * 0.1)
    assert b["total"] == pytest.approx(b["subtotal"] + b["contingency"], abs=0.005)
    assert b["per_capita"] == pytest.approx(b["total"] / cap, abs=0.01)


@pytest.mark.parametrize("minutes", [60, 95, 120, 150, 180, 240])
def test_run_of_show_is_contiguous_and_exact(minutes):
    p = planner.generate({"minutes": minutes})
    rows = [r for r in p["run_of_show"]]
    for a, b in zip(rows, rows[1:]):
        assert a["end"] == b["start"]
    main = [r for r in rows if not r["staff_only"] and r["segment"] != "签到入场"]
    assert sum(r["minutes"] for r in main) == minutes
    assert main[0]["start"] == "14:00"
    if p["walk"]:
        walk_seg = next(r for r in rows if r["segment"] == "老街漫步讲解")
        assert sum(w["talk_min"] + w["walk_after_min"] for w in p["walk"]) == walk_seg["minutes"]


def test_plan_has_required_sections():
    p = planner.generate({})
    for k in ("prep", "run_of_show", "roles", "materials", "budget", "risks", "accessibility", "privacy", "copy"):
        assert p[k], k
    assert any("雨" in r["risk"] for r in p["risks"])
    assert p["staff"] == sum(r["count"] for r in p["roles"])


def test_facts_only_from_kb():
    kb = json.loads((ROOT / "orders/23-oldstreet-guide/kb/buildings.json").read_text("utf-8"))
    known = {f["zh"]: f["src"] for b in kb for f in b["facts"]}
    p = planner.generate({})
    assert p["stops"]
    for s in p["stops"]:
        for pt in s["points"]:
            assert pt["text"] in known and pt["src"] == known[pt["text"]]
    ids = {s["id"] for s in p["sources"]}
    assert all(set(pt["src"]) <= ids for s in p["stops"] for pt in s["points"])


def test_theme_only_input_and_auto_kind():
    p = planner.generate({"theme": "汉口老照片读书分享会", "kind": "auto"})
    assert p["event"]["title"] == "汉口老照片读书分享会" and p["event"]["kind"] == "salon" and not p["stops"]


# ------------------------------------------------------------------ 广告法
@pytest.mark.parametrize("text,words", [("全网最好的活动", {"全网", "最好"}), ("国家级大师，第一次来江岸", {"国家级", "第一"}),
                                        ("顶级体验，100%满意", {"顶级", "100%", "100%满意"}), ("最后一站是工坊，最近的地铁站", set())])
def test_banned_words(text, words):
    assert {h["word"] for h in planner.check_banned(text)} == words


def test_generated_copy_is_clean_and_labelled():
    for kind in ("walk", "salon"):
        c = planner.generate({"kind": kind})["copy"]
        for k in ("wechat", "moments", "xhs", "notice", "wechat_title", "xhs_title"):
            assert not planner.check_banned(c[k]), (k, planner.check_banned(c[k]))
        for k in ("wechat", "moments", "xhs", "notice"):
            assert "AI 辅助生成" in c[k]


# ------------------------------------------------------------------ 名额 / 候补 / 递补
def test_capacity_waitlist_and_promotion(store):
    e = mk(store)
    rs = [reg(store, e["id"], i) for i in range(5)]
    assert [r["status"] for r in rs] == ["confirmed"] * 3 + ["waitlist"] * 2
    assert [r["wait_pos"] for r in rs[3:]] == [1, 2]
    out = store.cancel(e["id"], rs[1]["token"], now=cst_ts("2026-12-21", "10:00"))
    assert out["promoted"] == rs[3]["code"]
    assert store.reg(e["id"], rs[3]["token"])["status"] == "confirmed"
    assert store.reg(e["id"], rs[4]["token"])["wait_pos"] == 1
    c = store.counts(e["id"])
    assert (c["confirmed"], c["waitlist"], c["cancelled"]) == (3, 1, 1)
    # 候补者取消不触发递补
    assert store.cancel(e["id"], rs[4]["token"], now=cst_ts("2026-12-21", "11:00"))["promoted"] is None
    # 重复报名返回原记录
    again = store.register(e["id"], "测试0", "13900000000", "", "", True, now=cst_ts("2026-12-21", "12:00"))
    assert again["duplicate"] and again["token"] == rs[0]["token"]


def test_consent_required(store):
    e = mk(store)
    with pytest.raises(ValueError):
        store.register(e["id"], "某", "13900000000", consent=False)


# ------------------------------------------------------------------ 提醒时间（Asia/Shanghai）
def test_reminder_times_shanghai(store):
    e = mk(store)
    r = reg(store, e["id"], 1, email="x@example.com")
    with store._c() as c:
        rows = [dict(x) for x in c.execute("SELECT label, channel, due_ts FROM outbox WHERE reg_id=? AND kind='reminder'", (r["id"],))]
    due = {(x["label"], x["channel"]): datetime.fromtimestamp(x["due_ts"], CST).strftime("%Y-%m-%d %H:%M") for x in rows}
    assert due[("T-1天提醒", "站内信")] == "2027-01-08 14:00"
    assert due[("T-2小时提醒", "站内信")] == "2027-01-09 12:00"
    assert due[("T-1天提醒", "邮件")] == "2027-01-08 14:00"
    # UTC 下应是 06:00 / 04:00
    utc = {k: datetime.fromtimestamp(x["due_ts"], timezone.utc).strftime("%H:%M") for x in rows if x["channel"] == "站内信" for k in [x["label"]]}
    assert utc == {"T-1天提醒": "06:00", "T-2小时提醒": "04:00"}
    ics = notify.ics(store.event(e["id"]), r["code"])
    assert "DTSTART:20270109T060000Z" in ics and "TRIGGER:-PT1440M" in ics and "TRIGGER:-PT120M" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))


def test_dispatch_sends_only_due_and_skips_cancelled(store, monkeypatch):
    monkeypatch.delenv("SAIG_SMTP_HOST", raising=False)
    e = mk(store)
    a, b = reg(store, e["id"], 1, email="a@example.com"), reg(store, e["id"], 2)
    notify.dispatch(store, cst_ts("2026-12-20", "10:00"), e["id"])  # 报名确认
    done = notify.dispatch(store, cst_ts("2027-01-08", "13:59"), e["id"])
    assert done == []
    store.cancel(e["id"], b["token"], now=cst_ts("2027-01-01", "09:00"))
    done = notify.dispatch(store, cst_ts("2027-01-08", "14:00"), e["id"])
    got = {(o["reg_id"], o["channel"], o["status"]) for o in done if o["kind"] == "reminder"}
    assert got == {(a["id"], "站内信", "sent"), (a["id"], "邮件", "queued")}
    q = [o for o in store.outbox(e["id"]) if o["status"] == "queued"]
    assert q and all(o["note"] == notify.QUEUED_NOTE for o in q)
    inbox = store.reg(e["id"], a["token"])["inbox"]
    assert any(m["kind"] == "reminder" for m in inbox)
    assert not any(m["kind"] == "reminder" for m in store.reg(e["id"], b["token"])["inbox"])


def test_smtp_path_uses_mailer(store, monkeypatch):
    monkeypatch.setenv("SAIG_SMTP_HOST", "smtp.example.invalid")
    sent = []
    e = mk(store)
    reg(store, e["id"], 1, email="a@example.com")
    notify.dispatch(store, cst_ts("2027-01-08", "14:00"), e["id"], mailer=lambda to, s, b: sent.append((to, s)))
    assert ("a@example.com", "T-1天提醒：" + e["title"]) in sent


def test_scheduler_tick_sends_due(store):
    e = mk(store, date=datetime.now(CST).strftime("%Y-%m-%d"), start="23:59")
    r = store.register(e["id"], "某", "13900001111", "", "", True)
    sch = notify.Scheduler(store, interval=0.05)
    sch.tick()
    assert any(m["kind"] == "confirm" for m in store.reg(e["id"], r["token"])["inbox"])


# ------------------------------------------------------------------ 删除 / 隔离
def test_purge_after_n_days(store):
    e = mk(store, purge_days=7)
    rs = [reg(store, e["id"], i) for i in range(4)]
    store.checkin(e["id"], rs[0]["code"])
    store.add_feedback(e["id"], rs[0]["token"], 5, ["讲解精彩"], "好")
    end = store.event(e["id"])["end_ts"]
    assert store.purge_expired(end + 7 * 86400 - 60) == []
    assert store.purge_expired(end + 7 * 86400 + 1) == [e["id"]]
    with store._c() as c:
        assert c.execute("SELECT COUNT(*) FROM regs WHERE event_id=?", (e["id"],)).fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM outbox WHERE event_id=?", (e["id"],)).fetchone()[0] == 0
    raw = Path(store.path).read_bytes()
    assert b"13900000001" not in raw and "测试1".encode() not in raw
    s = store.stats(e["id"])
    assert s["total_signups"] == 4 and s["checked_in"] == 1 and s["feedback_n"] == 1 and s["purged"]
    assert any(a["action"] == "删除本活动报名数据" and a["actor"] == "系统" for a in store.audit_log(e["id"]))


def test_no_cross_event_access_store(store):
    a, b = mk(store), mk(store)
    ra = reg(store, a["id"], 1)
    with pytest.raises(KeyError):
        store.reg(b["id"], ra["token"])
    with pytest.raises(KeyError):
        store.cancel(b["id"], ra["token"])
    assert not store.checkin(b["id"], ra["code"])["ok"]
    assert not store.checkin(b["id"], f"SAIG24:{a['id']}:{ra['code']}")["ok"]
    assert store.regs(b["id"]) == []


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SAIG24_DATA", str(tmp_path))
    monkeypatch.setenv("SAIG24_NO_SCHEDULER", "1")
    monkeypatch.setenv("SAIG_HOST", "0.0.0.0")
    monkeypatch.delenv("SAIG_SMTP_HOST", raising=False)
    from fastapi.testclient import TestClient

    g = runpy.run_path(str(HERE / "backend" / "app.py"), run_name="app24_test")
    return TestClient(g["app"]), g


def test_api_isolation_and_purge_confirmation(client):
    c, g = client
    A = c.post("/api/events", json={"input": {"capacity": 2}}).json()
    B = c.post("/api/events", json={"input": {"capacity": 2, "title": "第二场——测试"}}).json()
    r = c.post(f"/api/pub/{A['id']}/register", json={"name": "甲", "phone": "13900002222", "consent": True}).json()
    assert c.get(f"/api/ev/{A['id']}/regs", headers={"X-Admin-Key": B["admin_key"]}).status_code == 403
    assert c.get(f"/api/ev/{A['id']}/export.csv?k={B['admin_key']}").status_code == 403
    assert c.get(f"/api/me/{B['id']}/{r['token']}").status_code == 404
    assert c.post(f"/api/pub/{A['id']}/register", json={"name": "乙", "phone": "13900003333"}).status_code == 400  # 未勾选同意
    csv_txt = c.get(f"/api/ev/{A['id']}/export.csv?k={A['admin_key']}").text
    assert "139****2222" in csv_txt and "13900002222" not in csv_txt
    assert not [p for p in g["app"].routes if "export" in getattr(p, "path", "") and "{eid}" not in p.path]
    H = {"X-Admin-Key": A["admin_key"]}
    assert c.post(f"/api/ev/{A['id']}/purge", json={"confirm": "随便"}, headers=H).status_code == 400
    title6 = c.get(f"/api/ev/{A['id']}", headers=H).json()["plan"]["event"]["title"][:6]
    assert c.post(f"/api/ev/{A['id']}/purge", json={"confirm": title6}, headers=H).json()["deleted"] == 1
    assert c.get(f"/api/me/{A['id']}/{r['token']}").status_code == 404
    actions = [a["action"] for a in c.get(f"/api/ev/{A['id']}/audit", headers=H).json()]
    assert "导出本活动名单 CSV" in actions and "删除本活动报名数据" in actions


def test_banned_copy_blocks_publish(client):
    c, _ = client
    r = c.post("/api/events", json={"input": {}, "copy": {"moments": "全网最好的老街活动"}})
    assert r.status_code == 400 and "全网" in r.json()["detail"]


# ------------------------------------------------------------------ 海报 / 签到二维码
def test_poster_qr_decodes_to_signup_url(client, tmp_path):
    import cv2
    import numpy as np
    from PIL import Image

    c, g = client
    A = c.post("/api/events", json={"input": {}}).json()
    assert A["signup_url"] == f"http://{g['lan_ip']()}:8024/s/{A['id']}"  # SAIG_HOST=0.0.0.0 → 局域网地址
    png = c.get(f"/api/ev/{A['id']}/file/poster.png?k={A['admin_key']}").content
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (3508, 2480)
    small = cv2.resize(img, (1240, 1754), interpolation=cv2.INTER_AREA)
    txt, _, _ = cv2.QRCodeDetector().detectAndDecode(small)
    assert txt == A["signup_url"]
    from common.moyi import aigc

    meta = aigc.read_any(Path(g["DATA"]) / f"ev{A['id']}" / "poster.png")
    assert "GB45438" in json.dumps(meta, ensure_ascii=False)
    pdf = c.get(f"/api/ev/{A['id']}/file/poster_A3.pdf?k={A['admin_key']}").content
    assert pdf[:4] == b"%PDF"
    from pypdf import PdfReader
    import io

    box = PdfReader(io.BytesIO(pdf)).pages[0].mediabox
    assert round(float(box.width) / 72 * 25.4) == 297 and round(float(box.height) / 72 * 25.4) == 420


def test_checkin_by_scanned_attendee_qr(client):
    import cv2
    import numpy as np

    c, _ = client
    A = c.post("/api/events", json={"input": {}}).json()
    r = c.post(f"/api/pub/{A['id']}/register", json={"name": "甲", "phone": "13900004444", "consent": True}).json()
    qr = c.get(f"/api/me/{A['id']}/{r['token']}/qr.png").content
    # 模拟摄像头：把二维码贴在灰色背景上再编码成 JPEG
    q = cv2.imdecode(np.frombuffer(qr, np.uint8), cv2.IMREAD_COLOR)
    frame = np.full((720, 960, 3), 120, np.uint8)
    frame[120:120 + q.shape[0], 240:240 + q.shape[1]] = q
    ok, jpg = cv2.imencode(".jpg", frame)
    H = {"X-Admin-Key": A["admin_key"], "Content-Type": "image/jpeg"}
    res = c.post(f"/api/ev/{A['id']}/scan", content=jpg.tobytes(), headers=H).json()
    assert res["found"] and res["ok"] and res["code"] == r["code"] and not res["already"]
    res2 = c.post(f"/api/ev/{A['id']}/scan", content=jpg.tobytes(), headers=H).json()
    assert res2["already"]


def test_summary_and_feedback_flow(client):
    c, g = client
    A = c.post("/api/events", json={"input": {"capacity": 2}}).json()
    H = {"X-Admin-Key": A["admin_key"]}
    toks = [c.post(f"/api/pub/{A['id']}/register", json={"name": f"人{i}", "phone": f"1390000555{i}", "consent": True}).json() for i in range(3)]
    assert c.post(f"/api/me/{A['id']}/{toks[0]['token']}/feedback", json={"rating": 5}).status_code == 400  # 活动未结束
    c.post(f"/api/ev/{A['id']}/checkin", json={"code": toks[1]["code"]}, headers=H)
    for _ in range(4):
        c.post(f"/api/ev/{A['id']}/simulate", headers=H)
    me = c.get(f"/api/me/{A['id']}/{toks[1]['token']}").json()
    assert me["feedback_open"]
    assert c.post(f"/api/me/{A['id']}/{toks[1]['token']}/feedback", json={"rating": 4, "tags": ["手作好玩"], "text": "好"}).json()["ok"]
    assert c.post(f"/api/me/{A['id']}/{toks[1]['token']}/feedback", json={"rating": 4}).status_code == 400
    s = c.get(f"/api/ev/{A['id']}/summary", headers=H).json()
    assert s["confirmed"] == 2 and s["checked_in"] == 1 and s["attendance_rate"] == 50.0 and s["rating_avg"] == 4 and s["suggestions"]
    pdf = c.get(f"/api/ev/{A['id']}/file/summary.pdf?k={A['admin_key']}")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
