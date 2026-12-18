"""复购率统计。口径（页面上原文展示）：

- 到店会员：统计期内至少到店 1 天的会员（同一天多单算 1 次到店）。
- 复购会员：统计期内到店 ≥2 个不同日期的会员。
- 复购率 = 复购会员 ÷ 到店会员。默认统计期为截至今天的 30 天。
- 新会员 14 天回访率：统计期内入会、且入会已满 14 天的会员中，入会当天之后 14 天内再次到店的占比。
- 会员消费占比：统计期内会员订单实付 ÷ 全部订单实付（不含已取消）。
已退出的会员仍按匿名编号计入历史统计，过去的数字不会因为有人退出而改变。
"""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import date, datetime, timedelta

from shop import db

DEF = {
    "到店会员": "统计期内至少到店 1 天的会员（同一天多单算 1 次）",
    "复购率": "统计期内到店 ≥2 个不同日期的会员 ÷ 到店会员",
    "新会员14天回访率": "统计期内入会且已满 14 天的会员中，入会当天之后 14 天内再次到店的占比",
    "会员消费占比": "会员订单实付 ÷ 全部订单实付（不含已取消）",
    "周复购率": "每天往前 7 天：到店 ≥2 个不同日期的会员 ÷ 到店会员",
}


def _ts(d: date) -> float:
    return time.mktime(datetime(d.year, d.month, d.day).timetuple())


def _day(ts: float) -> date:
    return date.fromtimestamp(ts)


def _visit_days(t0: float, t1: float) -> dict[int, set]:
    out = defaultdict(set)
    for r in db.q("SELECT member_id, ts FROM visits WHERE ts>=? AND ts<?", t0, t1):
        out[r["member_id"]].add(_day(r["ts"]))
    return out


def window(end: date | None = None, days: int = 30) -> tuple[date, date]:
    end = end or date.today()
    return end - timedelta(days=days - 1), end


def summary(end: date | None = None, days: int = 30) -> dict:
    start, end = window(end, days)
    t0, t1 = _ts(start), _ts(end + timedelta(days=1))
    vd = _visit_days(t0, t1)
    visitors = [m for m, s in vd.items() if s]
    repeaters = [m for m, s in vd.items() if len(s) >= 2]
    # new members: joined in window and at least 14 days ago
    cut = _ts(end - timedelta(days=13))
    cohort = db.q("SELECT id, join_ts FROM members WHERE join_ts>=? AND join_ts<?", t0, cut)
    returned = []
    for m in cohort:
        jd = _day(m["join_ts"])
        later = db.q1("SELECT 1 FROM visits WHERE member_id=? AND ts>=? AND ts<?", m["id"],
                      _ts(jd + timedelta(days=1)), _ts(jd + timedelta(days=15)))
        if later:
            returned.append(m["id"])
    pay_all = db.q1("SELECT COALESCE(SUM(pay),0) s, COUNT(*) n FROM orders WHERE created_ts>=? AND created_ts<? AND status!='已取消'", t0, t1)
    pay_mem = db.q1("""SELECT COALESCE(SUM(pay),0) s, COUNT(*) n FROM orders WHERE created_ts>=? AND created_ts<?
                       AND status!='已取消' AND member_id IS NOT NULL""", t0, t1)
    intervals = []
    for s in vd.values():
        ds = sorted(s)
        intervals += [(b - a).days for a, b in zip(ds, ds[1:])]
    # rolling 7-day trend
    trend = []
    first = db.q1("SELECT MIN(ts) t FROM visits")["t"]
    first_day = _day(first) if first else end
    for i in range(days):
        d = start + timedelta(days=i)
        if d - timedelta(days=6) < first_day:
            continue
        w = _visit_days(_ts(d - timedelta(days=6)), _ts(d + timedelta(days=1)))
        v = sum(1 for s in w.values() if s)
        r = sum(1 for s in w.values() if len(s) >= 2)
        trend.append({"date": d.isoformat(), "visitors": v, "repeaters": r, "rate": round(r / v, 4) if v else 0})
    members = db.q1("SELECT COUNT(*) n FROM members WHERE status='会员'")["n"]
    joined = db.q1("SELECT COUNT(*) n FROM members WHERE join_ts>=? AND join_ts<?", t0, t1)["n"]
    quitted = db.q1("SELECT COUNT(*) n FROM members WHERE quit_ts>=? AND quit_ts<?", t0, t1)["n"]
    cp = db.q1("""SELECT COUNT(*) n, SUM(status='已使用') used FROM coupons WHERE kind='生日券' AND issued_ts>=? AND issued_ts<?""",
               t0 - 30 * 86400, t1)
    return {
        "start": start.isoformat(), "end": end.isoformat(), "days": days, "definitions": DEF,
        "members": members, "joined": joined, "quitted": quitted,
        "visitors": len(visitors), "repeaters": len(repeaters),
        "repeat_rate": round(len(repeaters) / len(visitors), 4) if visitors else 0,
        "new_cohort": len(cohort), "new_returned": len(returned),
        "new_return_rate": round(len(returned) / len(cohort), 4) if cohort else 0,
        "member_pay": pay_mem["s"], "all_pay": pay_all["s"], "member_orders": pay_mem["n"], "all_orders": pay_all["n"],
        "member_pay_share": round(pay_mem["s"] / pay_all["s"], 4) if pay_all["s"] else 0,
        "avg_interval_days": round(sum(intervals) / len(intervals), 1) if intervals else None,
        "birthday_coupons": cp["n"] or 0, "birthday_used": cp["used"] or 0,
        "trend": trend,
    }


def drill(kind: str, end: date | None = None, days: int = 30) -> list[dict]:
    """The member list behind a number, so the owner can check it by hand."""
    start, end = window(end, days)
    t0, t1 = _ts(start), _ts(end + timedelta(days=1))
    vd = _visit_days(t0, t1)
    if kind == "visitors":
        ids = [m for m, s in vd.items() if s]
    elif kind == "repeaters":
        ids = [m for m, s in vd.items() if len(s) >= 2]
    elif kind == "once":
        ids = [m for m, s in vd.items() if len(s) == 1]
    elif kind in ("new_cohort", "new_returned", "new_lost"):
        cut = _ts(end - timedelta(days=13))
        ids = []
        for m in db.q("SELECT id, join_ts FROM members WHERE join_ts>=? AND join_ts<?", t0, cut):
            jd = _day(m["join_ts"])
            back = db.q1("SELECT 1 FROM visits WHERE member_id=? AND ts>=? AND ts<?", m["id"],
                         _ts(jd + timedelta(days=1)), _ts(jd + timedelta(days=15)))
            if kind == "new_cohort" or (kind == "new_returned") == bool(back):
                ids.append(m["id"])
    else:
        raise ValueError(kind)
    out = []
    for mid in ids:
        m = db.q1("SELECT id, nickname, phone, status, join_ts, points FROM members WHERE id=?", mid)
        if not m:
            continue
        ds = sorted(vd.get(mid, []))
        out.append({"id": mid, "nickname": m["nickname"], "status": m["status"],
                    "join": time.strftime("%Y-%m-%d", time.localtime(m["join_ts"])) if m["join_ts"] else "",
                    "visit_days": len(ds), "dates": [d.strftime("%m-%d") for d in ds], "points": m["points"]})
    out.sort(key=lambda r: (-r["visit_days"], r["id"]))
    return out
