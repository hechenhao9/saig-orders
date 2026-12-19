"""Acceptance self-checks for #34 (run: python -m pytest orders/34-shifts/tests -q)."""
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

_TMP = tempfile.mkdtemp()
os.environ["SAIG34_DB"] = str(Path(_TMP) / "test.db")
os.environ["SAIG34_NOW"] = "2026-12-17 09:30"      # a Thursday: Mon–Wed already have punches

from fastapi.testclient import TestClient  # noqa: E402

import app as appmod  # noqa: E402
from shiftcore import data, payroll, solver, voice  # noqa: E402
from shiftcore.store import Store, monday  # noqa: E402

client = TestClient(appmod.app)


def login(who, pin):
    r = client.post("/api/login", json={"who": who, "pin": pin})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}, r.json()["token"]


M, MTOK = login("manager", "8888")
WEEK = "2026-12-14"


# ---------------------------------------------------------------- 排班满足每人时段（30 分）
def test_seed_has_20_fictional_people():
    emps = client.get("/api/m/employees", headers=M).json()
    assert len(emps) == 20
    assert all(e["avail"] for e in emps)


def test_auto_schedule_zero_violations_and_reasons():
    r = client.post("/api/m/schedule/solve", headers=M, json={"week": WEEK}).json()
    assert r["violations"] == []
    assert r["hours_checked"] == r["stats"]["assigned_hours"] > 300
    assert r["stats"]["coverage_pct"] > 90
    texts = [g["text"] for g in r["coverage"]["gaps"]]
    assert texts and all("缺" in t and "：" in t for t in texts)
    assert any(t.startswith("周三") and "送餐巡场" in t for t in texts)


def test_every_hour_inside_availability_independent_recheck():
    """Re-check from raw employee rows, without using solver code at all."""
    emps = {e["id"]: e for e in client.get("/api/m/employees", headers=M).json()}
    sched = client.get(f"/api/m/schedule?week={WEEK}", headers=M).json()
    for s in sched["shifts"]:
        e = emps[s["emp"]]
        for h in range(s["start_h"], s["end_h"]):
            assert any(a <= h < b for a, b in e["avail"][str(s["day"])] or []), s
        assert s["station"] in e["qualified"]


def test_checker_catches_each_rule():
    emps = [{"id": 1, "name": "甲", "max_week": 6, "max_day": 4, "max_cont": 2, "rest": 2,
             "avail": {0: [[8, 14]], 1: [[8, 12]]}, "qualified": {"coffee"}, "prefer": []},
            {"id": 2, "name": "乙", "max_week": 20, "max_day": 8, "max_cont": 4, "rest": 1,
             "avail": {0: [[8, 20]]}, "qualified": {"coffee", "order"}, "prefer": []},
            {"id": 3, "name": "丙", "max_week": 20, "max_day": 8, "max_cont": 4, "rest": 1,
             "avail": {0: [[8, 20]]}, "qualified": {"coffee"}, "prefer": []}]
    robots = {"coffee": 2, "order": 2, "deliver": 3}
    S = lambda e, d, st, a, b: {"emp": e, "day": d, "station": st, "start": a, "end": b}  # noqa: E731
    rules = lambda shifts: {v["rule"] for v in solver.check(shifts, emps, robots)[0]}  # noqa: E731
    assert rules([S(1, 0, "coffee", 8, 10)]) == set()
    assert "H1" in rules([S(1, 0, "coffee", 13, 15)])                       # outside availability
    assert "H2" in rules([S(1, 0, "order", 8, 10)])                         # not trained
    assert "H3" in rules([S(2, 0, "coffee", 8, 10), S(2, 0, "order", 9, 11)])  # overlap
    assert "H5" in rules([S(1, 0, "coffee", 8, 11)])                        # continuous > 2
    assert "H6" in rules([S(1, 0, "coffee", 8, 10), S(1, 0, "coffee", 11, 13)])  # rest < 2h
    assert "H4" in rules([S(1, 0, "coffee", 8, 10), S(1, 0, "coffee", 12, 14), S(1, 1, "coffee", 8, 10), S(1, 1, "coffee", 10, 11)])
    assert "H7" in rules([S(1, 0, "coffee", 8, 10), S(2, 0, "coffee", 8, 10), S(3, 0, "coffee", 8, 10)])  # 3 people, 2 robots
    assert "H8" in rules([S(2, 0, "coffee", 8, 9)])                         # shorter than 2h


def test_solver_never_violates_on_random_teams():
    import random

    import evaluate
    rng = random.Random(1)
    robots = {s["id"]: s["robots"] for s in data.STATIONS}
    for _ in range(25):
        emps = evaluate.random_team(rng, rng.randint(5, 22))
        res = solver.solve(emps, data.default_demand(), robots)
        assert solver.check(res["shifts"], emps, robots)[0] == []


def test_manual_adjust_live_conflict_check():
    sched = client.get(f"/api/m/schedule?week={WEEK}", headers=M).json()
    sh = sched["shifts"][0]
    # moving the shift to a day nobody listed for this person must be refused with a reason
    emp = next(e for e in client.get("/api/m/employees", headers=M).json() if e["id"] == sh["emp"])
    bad_day = next(d for d in range(7) if not emp["avail"][str(d)])
    body = {"week": WEEK, "shift": {"emp": sh["emp"], "day": bad_day, "station": sh["station"], "start": sh["start_h"], "end": sh["end_h"]}, "exclude_id": sh["id"]}
    probs = client.post("/api/m/shifts/check", headers=M, json=body).json()["problems"]
    assert probs and "可工作时段" in probs[0]
    r = client.post("/api/m/shifts", headers=M, json={**body, "id": sh["id"]})
    assert r.status_code == 400
    cands = client.get(f"/api/m/shifts/{sh['id']}/candidates?week={WEEK}", headers=M).json()
    assert any(c["ok"] for c in cands) and any(not c["ok"] and c["why"] for c in cands)


def test_availability_edit_then_reschedule_respects_it():
    emps = client.get("/api/m/employees", headers=M).json()
    e = emps[0]
    avail = {str(d): [] for d in range(7)}
    avail["0"] = [[10, 12]]
    r = client.put(f"/api/m/employees/{e['id']}", headers=M, json={"avail": avail})
    assert r.status_code == 200
    rep = client.post("/api/m/schedule/solve", headers=M, json={"week": "2026-12-21"}).json()
    assert rep["violations"] == []
    mine = [s for s in rep["shifts"] if s["emp"] == e["id"]]
    assert all(s["day"] == 0 and 10 <= s["start_h"] and s["end_h"] <= 12 for s in mine)
    bad = client.put(f"/api/m/employees/{e['id']}", headers=M, json={"avail": {"0": [[6, 9]]}})
    assert bad.status_code == 400 and "营业时间" in bad.json()["detail"]
    client.put(f"/api/m/employees/{e['id']}", headers=M, json={"avail": e["avail"]})


def test_schedule_csv_and_ics():
    r = client.get(f"/api/m/schedule.csv?week={WEEK}&token={MTOK}")
    assert r.status_code == 200 and "姓名（虚构）" in r.text
    _, tok = login(1, "1234")
    ics = client.get(f"/api/me/calendar.ics?token={tok}")
    assert ics.text.startswith("BEGIN:VCALENDAR") and "BEGIN:VEVENT" in ics.text


# ---------------------------------------------------------------- 计时结算正确（25 分）
def dt(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


W = [(dt("2026-12-14 09:00:00"), dt("2026-12-14 13:00:00"))]


def sess(a, b, breaks=()):
    return {"start": dt(a), "end": dt(b), "breaks": [[dt(x), dt(y)] for x, y in breaks]}


def test_early_arrival_not_paid_break_deducted():
    r = payroll.session_pay(sess("2026-12-14 08:50:00", "2026-12-14 13:00:30", [("2026-12-14 11:00:00", "2026-12-14 11:12:30")]), W, False)
    # in-shift 4h = 240 min minus 12.5 min break -> 227.5 -> floor 227
    assert r["paid_min"] == 227 and r["ot_min"] == 0 and any("提前 10 分钟" in f for f in r["flags"])


def test_late_and_early_leave_paid_as_actual():
    r = payroll.session_pay(sess("2026-12-14 09:07:20", "2026-12-14 12:40:00"), W, False)
    assert r["paid_min"] == 212     # 3h32m40s -> 212
    assert any(f.startswith("迟到 7") for f in r["flags"]) and any(f.startswith("早退 20") for f in r["flags"])


def test_overtime_needs_approval_then_1_5x():
    s = sess("2026-12-14 09:00:00", "2026-12-14 13:30:00")
    pend = payroll.session_pay(s, W, False)
    ok = payroll.session_pay(s, W, True)
    assert pend["ot_pending_min"] == 30 and pend["ot_min"] == 0
    assert ok["ot_min"] == 30
    t = payroll.settle(2800, [ok], [])
    # 240 min * 28.00/60 = 112.00 ; 30 * 28.00 * 1.5 / 60 = 21.00
    assert t["amount_cents"] == 13300 and t["amount"] == "133.00"
    assert payroll.settle(2800, [pend], [])["amount_cents"] == 11200


def test_small_overrun_is_grace():
    r = payroll.session_pay(sess("2026-12-14 09:00:00", "2026-12-14 13:09:00"), W, False)
    assert r["ot_pending_min"] == 0 and r["paid_min"] == 240


@pytest.mark.parametrize("minutes,wage,cents", [(61, 2650, 2694), (3, 2610, 131), (1, 2700, 45), (1043, 2600, 45197), (0, 2600, 0)])
def test_rounding_half_up_once(minutes, wage, cents):
    t = payroll.settle(wage, [{"paid_min": minutes, "ot_min": 0, "ot_pending_min": 0, "open": False}], [])
    assert t["amount_cents"] == cents
    assert Fraction(t["amount_exact"]) == Fraction(minutes * wage, 60)


def test_round_half_up_helper():
    assert payroll.round_half_up(Fraction(1, 2)) == 1
    assert payroll.round_half_up(Fraction(3, 2)) == 2
    assert payroll.round_half_up(Fraction(149, 100)) == 1


def test_sessions_from_messy_punches():
    P = lambda i, t, k: {"id": i, "ts": dt("2026-12-14 " + t), "kind": k}  # noqa: E731
    s, anomalies = payroll.build_sessions([P(1, "09:00:00", "start"), P(2, "09:01:00", "start"), P(3, "10:00:00", "break_end"),
                                           P(4, "11:00:00", "break_start"), P(5, "11:10:00", "end")])
    assert len(s) == 1 and len(anomalies) == 2
    assert s[0]["breaks"][0][1] == dt("2026-12-14 11:10:00")


def test_payroll_api_sum_matches_rows_and_csv():
    r = client.get("/api/m/payroll?start=2026-12-07&end=2026-12-13", headers=M).json()
    assert len(r["rows"]) == 20
    assert r["total_cents"] == sum(x["amount_cents"] for x in r["rows"]) > 0
    for x in r["rows"]:
        exact = Fraction(x["regular_min"] * x["wage_cents"], 60) + Fraction(x["ot_min"] * x["wage_cents"] * 3, 120)
        assert Fraction(x["amount_exact"]) == exact
        assert x["amount_cents"] == payroll.round_half_up(exact)
    assert any(x["training_min"] for x in r["rows"]) and any(x["ot_min"] for x in r["rows"])
    csv = client.get(f"/api/m/payroll.csv?start=2026-12-07&end=2026-12-13&token={MTOK}").text
    assert "应发(元)" in csv and r["total"] in csv


def test_correct_punch_with_audit_trail():
    d = client.get("/api/m/punches/2?start=2026-12-07&end=2026-12-13", headers=M).json()
    p = next(x for x in d["punches"] if x["kind"] == "end")
    before = d["settlement"]["amount_cents"]
    assert client.post(f"/api/m/punches/{p['id']}/correct", headers=M, json={"ts": p["ts"], "reason": ""}).status_code == 400
    new_ts = (dt(p["ts"]) - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    assert client.post(f"/api/m/punches/{p['id']}/correct", headers=M, json={"ts": new_ts, "reason": "本人反馈提前结束"}).status_code == 200
    d2 = client.get("/api/m/punches/2?start=2026-12-07&end=2026-12-13", headers=M).json()
    a = d2["audit"][0]
    assert a["old"] == p["ts"] and a["new"] == new_ts and a["by"] == "店长" and a["reason"] == "本人反馈提前结束"
    assert d2["settlement"]["amount_cents"] < before


# ---------------------------------------------------------------- 员工端：上岗计时、培训打卡
def test_punch_flow_and_states(monkeypatch):
    h, _ = login(4, "1234")
    monkeypatch.setenv("SAIG34_NOW", "2026-12-17 14:02")
    r = client.post("/api/me/punch", headers=h, json={"action": "start"})
    assert r.status_code == 200 and r.json()["ts"].endswith("14:02:00")
    assert client.post("/api/me/punch", headers=h, json={"action": "start"}).status_code == 409
    monkeypatch.setenv("SAIG34_NOW", "2026-12-17 15:00")
    assert client.post("/api/me/punch", headers=h, json={"action": "break"}).json()["state"]["state"] == "break"
    monkeypatch.setenv("SAIG34_NOW", "2026-12-17 15:15")
    client.post("/api/me/punch", headers=h, json={"action": "resume"})
    monkeypatch.setenv("SAIG34_NOW", "2026-12-17 16:00")
    end = client.post("/api/me/punch", headers=h, json={"action": "end"}).json()
    assert end["state"]["state"] == "off"
    pay = client.get("/api/me/pay", headers=h).json()
    today = [s for s in pay["sessions"] if s["date"] == "2026-12-17"][0]
    assert today["break_sec"] == 15 * 60


def test_training_quiz_unlocks_station():
    h, _ = login(3, "1234")      # 陈语桐: 送餐巡场 not trained in the demo
    me = client.get("/api/me", headers=h).json()
    assert "deliver" not in me["profile"]["qualified"]
    rec = client.post("/api/me/training/m_deliver/start", headers=h).json()
    bad = client.post("/api/me/training/m_deliver/submit", headers=h, json={"answers": [0, 0, 0], "id": rec["id"]}).json()
    assert not bad["passed"] and bad["wrong"]
    rec = client.post("/api/me/training/m_deliver/start", headers=h).json()
    answers = [q["answer"] for q in data.MODULE_BY_ID["m_deliver"]["quiz"]]
    ok = client.post("/api/me/training/m_deliver/submit", headers=h, json={"answers": answers, "id": rec["id"]}).json()
    assert ok["passed"] and "deliver" in ok["qualified"]
    recs = client.get("/api/me", headers=h).json()["training"]
    assert sum(1 for t in recs if t["module"] == "m_deliver") == 2       # both attempts are recorded (打卡)


def test_auth_and_roles():
    assert client.post("/api/login", json={"who": 1, "pin": "0000"}).status_code == 401
    h, _ = login(1, "1234")
    assert client.get("/api/m/employees", headers=h).status_code == 403
    assert client.get("/api/me").status_code == 401


# ---------------------------------------------------------------- 读屏和语音操作（命令解析）
@pytest.mark.parametrize("text,intent", [
    ("开始上岗", "start"), ("开始上港", "start"), ("我要休息一下", "break"), ("结束休息", "resume"), ("下班了", "end"),
    ("今天几点上班？", "today"), ("我的排班", "schedule"), ("本周工资多少", "pay"), ("结算", "pay"),
    ("放大字体", "bigger"), ("高对比", "contrast"), ("帮助", "help"), ("上岗多久了", "timer"), ("你好", None), ("不要下班", None)])
def test_voice_parser(text, intent):
    assert voice.parse(text)["intent"] == intent
    assert client.post("/api/voice/parse", json={"text": text}).json()["intent"] == intent


def test_voice_accuracy_on_eval_set():
    import evaluate
    r = evaluate.eval_voice()
    assert r["accuracy_pct"] >= 95


def test_frontend_accessibility_markup():
    html = client.get("/").text
    for needle in ('lang="zh-CN"', 'class="skip-link" href="#main"', '<main id="main"', '<nav id="nav"', 'aria-live="polite"', "<header"):
        assert needle in html
    js = (HERE / "frontend" / "employee.js").read_text("utf-8")
    assert "SpeechRecognition" in (HERE / "frontend" / "core.js").read_text("utf-8")
    assert 'role="timer"' in js and "cmd-input" in js


def test_no_disrespectful_words_in_ui_and_data():
    banned = ["残废", "残疾人员工", "病人", "可怜", "弱者", "智障", "瘸", "聋子", "瞎子", "缺陷"]
    texts = [p.read_text("utf-8") for p in (HERE / "frontend").glob("*")] + [(HERE / "backend" / "shiftcore" / "data.py").read_text("utf-8")]
    for t in texts:
        for b in banned:
            assert b not in t
