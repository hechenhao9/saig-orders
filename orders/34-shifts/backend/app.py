"""#34 助残机器人咖啡厅远程上岗排班 — local web app (http://127.0.0.1:8034/)."""
import csv
import io
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import Header, HTTPException, Query  # noqa: E402
from fastapi.responses import Response  # noqa: E402
from saig.server import make_app, run  # noqa: E402

from shiftcore import data, payroll, voice  # noqa: E402
from shiftcore.store import Store, fmt, monday, now  # noqa: E402

app = make_app(HERE, "#34 助残机器人咖啡厅远程上岗排班")
_STORE = None


def store() -> Store:
    global _STORE
    if _STORE is None:
        _STORE = Store()
    return _STORE


def auth(tok, role=None):
    s = store().session(tok)
    if not s:
        raise HTTPException(401, "请先登录")
    if role and s["role"] != role:
        raise HTTPException(403, "没有权限")
    return s


def week_or_current(week):
    if week:
        return monday(date.fromisoformat(week)).isoformat()
    return monday(now().date()).isoformat()


def csv_response(rows, name):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


# ------------------------------------------------------------------ public
@app.get("/api/info")
def info():
    t = now()
    return {"engine": "离线引擎",
            "now": fmt(t), "week": monday(t.date()).isoformat(), "days": data.DAYS, "open": data.OPEN_H, "close": data.CLOSE_H,
            "stations": data.STATIONS, "accommodations": data.ACCOMMODATIONS, "min_shift": data.MIN_SHIFT_H,
            "rules": payroll.__doc__.strip().splitlines()[3:], "voice": voice.help_list()}


@app.get("/api/people")
def people():
    return [{"id": e["id"], "name": e["name"]} for e in store().employees()]


@app.post("/api/login")
def login(body: dict):
    r = store().login(body.get("who"), str(body.get("pin", "")))
    if not r:
        raise HTTPException(401, "姓名或 PIN 不对，请再试一次")
    if r["emp"]:
        r["name"] = store().employee(r["emp"])["name"]
    return r


@app.post("/api/voice/parse")
def voice_parse(body: dict):
    text = str(body.get("text", ""))[:100]
    r = voice.parse(text)
    if r["intent"] is None and r.get("reason") == "没有听懂":
        r = _ai_intent(text, r)
    return r


def _ai_intent(text: str, r: dict) -> dict:
    """规则没听懂时（口音、说法不同、表达不完整），让大模型从固定的操作清单里选一个；选不出就仍然“没听懂”，绝不执行清单外的操作。"""
    import sys as _s
    _s.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
    from saig import llm
    if not llm.enabled() or not text.strip():
        return r
    menu = {i: (l, ph[:4]) for i, l, ph in voice.INTENTS}
    data = llm.chat_json([
        {"role": "system", "content": "你在帮一位残障伙伴用语音操作咖啡厅远程上岗系统。把他说的话对应到下面某一个操作上，"
                                      "拿不准、或者话里有否定（不要、别）就填 null。只输出 JSON：{\"intent\": \"操作键或null\"}\n操作清单：\n"
                                      + "\n".join(f"{k}: {v[0]}（例：{'、'.join(v[1])}）" for k, v in menu.items())},
        {"role": "user", "content": text}], temperature=0, max_tokens=40, order="34", purpose="语音指令理解")
    it = data.get("intent") if isinstance(data, dict) else None
    if it in menu:
        return {"intent": it, "label": menu[it][0], "confidence": r["confidence"], "matched": "大模型理解",
                "normalized": r["normalized"], "by": "llm", "model": llm.status()["model"]}
    return r


@app.get("/api/modules")
def modules():
    return [{**{k: v for k, v in m.items() if k != "quiz"},
             "quiz": [{"q": q["q"], "options": q["options"]} for q in m["quiz"]]} for m in data.MODULES]


# ------------------------------------------------------------------ manager
@app.get("/api/m/employees")
def m_employees(x_token: str = Header(None)):
    auth(x_token, "manager")
    S = store()
    wk = monday(now().date()).isoformat()
    hours = {}
    for r in S.shifts(wk):
        hours[r["emp"]] = hours.get(r["emp"], 0) + r["end_h"] - r["start_h"]
    return [{**e, "week_hours": hours.get(e["id"], 0)} for e in S.employees()]


@app.put("/api/m/employees/{eid}")
def m_update_employee(eid: int, body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    try:
        return store().update_employee(eid, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except KeyError:
        raise HTTPException(404, "没有这位伙伴")


@app.get("/api/m/demand")
def m_demand(x_token: str = Header(None)):
    auth(x_token, "manager")
    return {"need": store().need(), "robots": store().robots()}


@app.put("/api/m/demand")
def m_set_demand(body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    store().set_demand(body.get("need", {}), body.get("robots"))
    return {"ok": True}


@app.get("/api/m/schedule")
def m_schedule(week: str = None, x_token: str = Header(None)):
    auth(x_token, "manager")
    return store().schedule_report(week_or_current(week))


@app.post("/api/m/schedule/solve")
def m_solve(body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    wk = week_or_current(body.get("week"))
    t0 = datetime.now()
    res = store().auto_schedule(wk, keep_manual=body.get("keep_manual", True))
    rep = store().schedule_report(wk)
    rep["solve_ms"] = int((datetime.now() - t0).total_seconds() * 1000)
    rep["fair_moves"] = res["fair_moves"]
    return rep


@app.post("/api/m/shifts/check")
def m_check(body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    return {"problems": store().check_shift(week_or_current(body.get("week")), body["shift"], body.get("exclude_id"))}


@app.post("/api/m/shifts")
def m_add_shift(body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    try:
        return {"id": store().save_shift(week_or_current(body.get("week")), body["shift"], body.get("id"))}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/m/shifts/{sid}")
def m_del_shift(sid: int, x_token: str = Header(None)):
    auth(x_token, "manager")
    store().delete_shift(sid)
    return {"ok": True}


@app.get("/api/m/shifts/{sid}/candidates")
def m_candidates(sid: int, week: str = None, x_token: str = Header(None)):
    auth(x_token, "manager")
    return store().candidates_for(week_or_current(week), sid)


@app.get("/api/m/schedule.csv")
def m_schedule_csv(week: str = None, token: str = Query(None)):
    auth(token, "manager")
    wk = week_or_current(week)
    rows = [["日期", "星期", "姓名（虚构）", "岗位", "开始", "结束", "时长(小时)", "来源"]]
    for r in store().shifts(wk):
        rows.append([r["date"], data.DAYS[r["day"]], r["name"], r["station_name"], f"{r['start_h']:02d}:00",
                     f"{r['end_h']:02d}:00", r["end_h"] - r["start_h"], "自动排班" if r["source"] == "auto" else "手动调整"])
    return csv_response(rows, f"schedule_{wk}.csv")


def period(start, end):
    if start and end:
        return date.fromisoformat(start), date.fromisoformat(end)
    wk = monday(now().date()) - timedelta(days=7)
    return wk, wk + timedelta(days=6)


@app.get("/api/m/payroll")
def m_payroll(start: str = None, end: str = None, x_token: str = Header(None)):
    auth(x_token, "manager")
    a, b = period(start, end)
    return store().settlement_all(a, b)


@app.get("/api/m/payroll.csv")
def m_payroll_csv(start: str = None, end: str = None, token: str = Query(None)):
    auth(token, "manager")
    a, b = period(start, end)
    res = store().settlement_all(a, b)
    rows = [["结算期", "姓名（虚构）", "时薪(元)", "排班(分钟)", "排班内计薪(分钟)", "培训计薪(分钟)", "正常计薪合计(分钟)",
             "加班已确认(分钟)", "排班外待确认(分钟)", "迟到次数", "早退次数", "应发(元)", "精确值(分)", "计算式"]]
    for r in res["rows"]:
        rows.append([f"{res['start']}~{res['end']}", r["name"], r["wage"], r["scheduled_min"], r["shift_min"], r["training_min"],
                     r["regular_min"], r["ot_min"], r["ot_pending_min"], r["late_count"], r["early_leave_count"], r["amount"],
                     r["amount_exact"], " | ".join(r["lines"])])
    rows.append(["合计", "", "", "", "", "", "", "", "", "", "", res["total"], "", ""])
    return csv_response(rows, f"settlement_{res['start']}_{res['end']}.csv")


@app.get("/api/m/punches/{eid}")
def m_punches(eid: int, start: str = None, end: str = None, x_token: str = Header(None)):
    auth(x_token, "manager")
    a, b = period(start, end)
    S = store()
    return {"punches": [{k: v for k, v in p.items() if k != "dt"} for p in S.punches(eid, a, b)],
            "settlement": S.settlement(eid, a, b), "audit": S.audit(eid)}


@app.post("/api/m/punches/{pid}/correct")
def m_correct(pid: int, body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    try:
        store().correct_punch(pid, body["ts"], "店长", body.get("reason", ""))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"无法更正：{e}")
    return {"ok": True}


@app.post("/api/m/punches")
def m_add_punch(body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    try:
        return {"id": store().add_manual_punch(int(body["emp"]), body["ts"], body["kind"], "店长", body.get("reason", ""))}
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"无法补录：{e}")


@app.delete("/api/m/punches/{pid}")
def m_del_punch(pid: int, reason: str = "", x_token: str = Header(None)):
    auth(x_token, "manager")
    try:
        store().delete_punch(pid, "店长", reason)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"无法作废：{e}")
    return {"ok": True}


@app.post("/api/m/approve")
def m_approve(body: dict, x_token: str = Header(None)):
    auth(x_token, "manager")
    store().approve(int(body["emp"]), body["day"], bool(body.get("ok", True)), "店长", body.get("note", ""))
    return {"ok": True}


@app.get("/api/m/audit")
def m_audit(x_token: str = Header(None)):
    auth(x_token, "manager")
    return store().audit()


# ------------------------------------------------------------------ employee (also usable by manager for an emp id)
def me_id(tok):
    s = auth(tok, "employee")
    return s["emp"]


@app.get("/api/me")
def me(x_token: str = Header(None)):
    eid = me_id(x_token)
    S = store()
    t = now()
    wk = monday(t.date()).isoformat()
    nxt = (monday(t.date()) + timedelta(days=7)).isoformat()
    e = S.employee(eid)
    trainings = S.training_records(eid)
    return {"profile": {k: e[k] for k in ("id", "name", "wage_cents", "max_week", "max_day", "acc", "qualified", "prefer")},
            "wage": payroll.yuan(e["wage_cents"]), "now": fmt(t), "today": t.date().isoformat(),
            "week": S.shifts(wk, eid), "next_week": S.shifts(nxt, eid), "duty": S.duty_state(eid),
            "training": [{k: r[k] for k in ("module", "started_at", "finished_at", "score", "total", "passed")} for r in trainings]}


@app.post("/api/me/punch")
def me_punch(body: dict, x_token: str = Header(None)):
    eid = me_id(x_token)
    try:
        return store().punch(eid, body.get("action"))
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/me/pay")
def me_pay(x_token: str = Header(None)):
    eid = me_id(x_token)
    a = monday(now().date())
    return store().settlement(eid, a, a + timedelta(days=6))


@app.put("/api/me/prefs")
def me_prefs(body: dict, x_token: str = Header(None)):
    store().set_prefs(me_id(x_token), body)
    return {"ok": True}


@app.post("/api/me/training/{mid}/start")
def me_train_start(mid: str, x_token: str = Header(None)):
    try:
        return store().training_start(me_id(x_token), mid)
    except KeyError:
        raise HTTPException(404, "没有这个培训模块")


@app.post("/api/me/training/{mid}/submit")
def me_train_submit(mid: str, body: dict, x_token: str = Header(None)):
    if mid not in data.MODULE_BY_ID:
        raise HTTPException(404, "没有这个培训模块")
    return store().training_submit(me_id(x_token), mid, [int(a) if a is not None else -1 for a in body.get("answers", [])], body.get("id"))


@app.get("/api/me/calendar.ics")
def me_ics(token: str = Query(None), emp: int = None):
    s = auth(token)
    eid = s["emp"] if s["role"] == "employee" else emp
    if eid is None:
        raise HTTPException(400, "缺少员工")
    S = store()
    t = now()
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SAIG34//shifts//ZH", "CALSCALE:GREGORIAN", "X-WR-CALNAME:机器人咖啡厅排班"]
    for wk in (monday(t.date()), monday(t.date()) + timedelta(days=7)):
        for r in S.shifts(wk.isoformat(), eid):
            d = r["date"].replace("-", "")
            lines += ["BEGIN:VEVENT", f"UID:saig34-{r['id']}@local", f"DTSTAMP:{t:%Y%m%dT%H%M%S}",
                      f"DTSTART:{d}T{r['start_h']:02d}0000", f"DTEND:{d}T{r['end_h']:02d}0000",
                      f"SUMMARY:远程上岗 · {r['station_name']}", "DESCRIPTION:机器人咖啡厅远程上岗（演示数据）", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return Response("\r\n".join(lines) + "\r\n", media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=shifts_{eid}.ics"})


if __name__ == "__main__":
    run(app, 8034)
