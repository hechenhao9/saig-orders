"""计时结算 — exact integer / Fraction arithmetic, no floats.

规则（界面和 README 原文展示）：
 R1 计薪时段 = 实际上岗时间 ∩ 排班时段；提前到岗不计薪，迟到、早退按实际时间。
 R2 休息不计薪：休息开始到休息结束之间的时间从计薪中扣除。
 R3 每次上岗的计薪时长按秒累计后向下取整到整分钟。
 R4 排班结束后继续上岗（或无排班上岗）记为“排班外时长”，店长确认后按时薪 1.5 倍计入；未确认的不计入；
    当天不足 10 分钟的排班外时长视为正常交接，不计也不提示。
 R5 在线培训：每个模块第一次通过测验时计薪，时长按实际用时、不超过该模块标准时长。
 R6 应发 = 正常分钟 × 时薪 ÷ 60 + 加班分钟 × 时薪 × 1.5 ÷ 60，合计后四舍五入到分（只取整一次）。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from fractions import Fraction

LATE_GRACE_MIN = 5
OT_GRACE_MIN = 10
OT_RATE = Fraction(3, 2)


def yuan(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


def frac_yuan(fr: Fraction) -> str:
    """Exact yuan amount with 4 decimals and an ellipsis when it does not terminate there."""
    y = fr / 100
    q = (y * 10000)
    whole = q.numerator // q.denominator
    exact = q.denominator == 1
    s = f"{whole // 10000:,}.{whole % 10000:04d}"
    return s if exact else s + "…"


def round_half_up(fr: Fraction) -> int:
    """Fraction (in cents) -> int cents, 0.5 rounds away from zero."""
    if fr >= 0:
        return int((fr + Fraction(1, 2)) // 1)
    return -int((-fr + Fraction(1, 2)) // 1)


def _overlap(a0, a1, b0, b1):
    s, e = max(a0, b0), min(a1, b1)
    return max(0.0, (e - s).total_seconds()) if e > s else 0.0


def build_sessions(punches):
    """punches: sorted list of dict(id, ts: datetime, kind in start/break_start/break_end/end).
    -> (sessions, anomalies). A session = dict(start, end|None, breaks=[(s, e|None)], punch_ids)."""
    sessions, anomalies, cur = [], [], None
    for p in sorted(punches, key=lambda x: (x["ts"], x["id"])):
        k = p["kind"]
        if k == "start":
            if cur is not None:
                anomalies.append({"punch": p["id"], "msg": f"{p['ts']:%m-%d %H:%M} 重复“开始上岗”，已忽略"})
                continue
            cur = {"start": p["ts"], "end": None, "breaks": [], "punch_ids": [p["id"]]}
        elif cur is None:
            anomalies.append({"punch": p["id"], "msg": f"{p['ts']:%m-%d %H:%M} 未开始上岗就打了“{KIND_NAME[k]}”，已忽略"})
        elif k == "break_start":
            if cur["breaks"] and cur["breaks"][-1][1] is None:
                anomalies.append({"punch": p["id"], "msg": f"{p['ts']:%m-%d %H:%M} 重复“开始休息”，已忽略"})
                continue
            cur["breaks"].append([p["ts"], None])
            cur["punch_ids"].append(p["id"])
        elif k == "break_end":
            if not cur["breaks"] or cur["breaks"][-1][1] is not None:
                anomalies.append({"punch": p["id"], "msg": f"{p['ts']:%m-%d %H:%M} 未开始休息就“结束休息”，已忽略"})
                continue
            cur["breaks"][-1][1] = p["ts"]
            cur["punch_ids"].append(p["id"])
        elif k == "end":
            if cur["breaks"] and cur["breaks"][-1][1] is None:
                cur["breaks"][-1][1] = p["ts"]          # 休息中直接结束：休息到结束为止
            cur["end"] = p["ts"]
            cur["punch_ids"].append(p["id"])
            sessions.append(cur)
            cur = None
    if cur is not None:
        sessions.append(cur)                         # still on duty
    return sessions, anomalies


KIND_NAME = {"start": "开始上岗", "break_start": "开始休息", "break_end": "结束休息", "end": "结束上岗"}


def session_pay(sess, windows, ot_approved: bool):
    """windows: list of (start_dt, end_dt) scheduled that day. Returns minute figures + flags."""
    a, b = sess["start"], sess["end"]
    out = {"date": a.date().isoformat(), "start": a, "end": b, "open": b is None, "flags": [],
           "work_sec": 0, "break_sec": 0, "paid_min": 0, "early_sec": 0, "extra_min": 0, "ot_min": 0,
           "ot_pending_min": 0, "windows": windows}
    if b is None:
        out["flags"].append("上岗中，结束后结算")
        return out
    breaks = [(s, e) for s, e in sess["breaks"] if e is not None and e > s]
    out["work_sec"] = (b - a).total_seconds()
    out["break_sec"] = sum(_overlap(s, e, a, b) for s, e in breaks)
    in_shift = sum(_overlap(a, b, w0, w1) for w0, w1 in windows)
    in_shift -= sum(_overlap(s, e, w0, w1) for s, e in breaks for w0, w1 in windows)
    if windows:
        first = min(w0 for w0, _ in windows)
        last = max(w1 for _, w1 in windows)
        early = _overlap(a, b, a - timedelta(days=1), first) - sum(_overlap(s, e, a - timedelta(days=1), first) for s, e in breaks)
        out["early_sec"] = early
        if a > first + timedelta(minutes=LATE_GRACE_MIN):
            out["flags"].append(f"迟到 {int((a - first).total_seconds() // 60)} 分钟（按实际计）")
        if b < last - timedelta(minutes=LATE_GRACE_MIN):
            out["flags"].append(f"早退 {int((last - b).total_seconds() // 60)} 分钟（按实际计）")
        if early >= LATE_GRACE_MIN * 60:
            out["flags"].append(f"提前 {int(early // 60)} 分钟到岗（不计薪）")
    else:
        early = 0.0
        out["flags"].append("当天无排班")
    worked = out["work_sec"] - out["break_sec"]
    extra = max(0.0, worked - in_shift - early)
    out["paid_min"] = int(max(0.0, in_shift) // 60)
    out["extra_min"] = int(extra // 60)
    if out["extra_min"] < OT_GRACE_MIN and windows:
        out["extra_min"] = 0
    if out["extra_min"] > 0:
        if ot_approved:
            out["ot_min"] = out["extra_min"]
            out["flags"].append(f"排班外 {out['extra_min']} 分钟，店长已确认按 1.5 倍")
        else:
            out["ot_pending_min"] = out["extra_min"]
            out["flags"].append(f"排班外 {out['extra_min']} 分钟，待店长确认")
    return out


def settle(wage_cents: int, sessions_pay, training_items):
    """Totals for one person and one pay period, plus the formula lines shown to people."""
    reg = sum(s["paid_min"] for s in sessions_pay)
    trn = sum(t["paid_min"] for t in training_items)
    ot = sum(s["ot_min"] for s in sessions_pay)
    pending = sum(s["ot_pending_min"] for s in sessions_pay)
    regular_min = reg + trn
    reg_amt = Fraction(regular_min * wage_cents, 60)
    ot_amt = Fraction(ot * wage_cents, 60) * OT_RATE
    total = reg_amt + ot_amt
    cents = round_half_up(total)
    w = yuan(wage_cents)
    lines = [
        f"① 排班内上岗：{len([s for s in sessions_pay if not s['open']])} 次，计薪 {reg} 分钟（每次按秒累计、向下取整到分钟，已扣除休息）",
        f"② 在线培训：{len(training_items)} 个模块，计薪 {trn} 分钟（不超过模块标准时长）",
        f"③ 正常计薪 ({reg} + {trn}) = {regular_min} 分钟 × {w} 元/小时 ÷ 60 = {frac_yuan(reg_amt)} 元",
        f"④ 加班（店长已确认）{ot} 分钟 × {w} 元/小时 × 1.5 ÷ 60 = {frac_yuan(ot_amt)} 元",
        f"⑤ 合计 {frac_yuan(total)} 元，四舍五入到分 = {yuan(cents)} 元",
    ]
    if pending:
        lines.append(f"另有排班外 {pending} 分钟待店长确认，确认前不计入。")
    return {"regular_min": regular_min, "shift_min": reg, "training_min": trn, "ot_min": ot, "ot_pending_min": pending,
            "amount_exact": f"{total.numerator}/{total.denominator}", "amount_cents": cents, "amount": yuan(cents),
            "lines": lines}


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
