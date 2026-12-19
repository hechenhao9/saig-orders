"""Measurable acceptance checks for #34 -> eval_results.json

  1) 排班满足每人时段：演示数据 3 周 + 200 组随机生成的团队，独立校验器复核每个上岗小时，统计违反数。
  2) 计时结算正确：500 个随机上岗记录，用“逐秒模拟”的独立算法重算计薪分钟，再用整数分重算金额，对比结果。
  3) 语音 / 文字指令：90 句测试说法（含识别错字、口语、否定句、无关句），统计意图识别准确率。
Run:  python orders/34-shifts/backend/evaluate.py
"""
from __future__ import annotations

import json
import random
import sys
import tempfile
import time
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))

from shiftcore import data, payroll, solver, voice  # noqa: E402


# ---------------------------------------------------------------- 1) schedule
def random_team(rng, n=20):
    emps = []
    for i in range(1, n + 1):
        avail = {}
        for d in range(7):
            if rng.random() < 0.35:
                avail[d] = []
                continue
            s = rng.randint(8, 16)
            e = rng.randint(s + 2, 20)
            spans = [[s, e]]
            if e <= 15 and rng.random() < 0.3:
                s2 = rng.randint(e + 1, 18)
                spans.append([s2, rng.randint(s2 + 1, 20)])
            avail[d] = spans
        acc = rng.sample(list(data.ACCOMMODATIONS), rng.randint(0, 2))
        emps.append({"id": i, "name": f"测试{i}", "max_week": rng.randint(6, 30), "max_day": rng.randint(3, 8),
                     "max_cont": 2 if "short_block" in acc else 4, "rest": 2 if "long_rest" in acc else 1,
                     "avail": avail, "qualified": set(rng.sample(["coffee", "order", "deliver"], rng.randint(1, 3))),
                     "prefer": []})
    return emps


def eval_schedule(n_random=200):
    from shiftcore.store import Store, monday, now
    out = {}
    with tempfile.TemporaryDirectory() as td:
        S = Store(Path(td) / "eval.db")
        wk = monday(now().date())
        weeks = []
        for k in (-1, 0, 1):
            w = (wk + timedelta(days=7 * k)).isoformat()
            t0 = time.perf_counter()
            S.auto_schedule(w)
            ms = (time.perf_counter() - t0) * 1000
            r = S.schedule_report(w)
            weeks.append({"week": w, "violations": len(r["violations"]), "hours_checked": r["hours_checked"],
                          "shifts": r["stats"]["shift_count"], "coverage_pct": r["stats"]["coverage_pct"],
                          "gaps_with_reason": len(r["coverage"]["gaps"]), "solve_ms": round(ms, 1),
                          "load_min_max_pct": [r["stats"]["load_min_pct"], r["stats"]["load_max_pct"]]})
        out["demo_weeks"] = weeks
        wed = [g["text"] for g in S.schedule_report(wk.isoformat())["coverage"]["gaps"] if g["day"] == 2 and g["station"] == "deliver"]
        out["example_reason"] = wed[-1] if wed else ""
    rng = random.Random(2026)
    robots = {s["id"]: s["robots"] for s in data.STATIONS}
    need = data.default_demand()
    tot_v = tot_h = tot_need = tot_cov = 0
    worst = 0.0
    t0 = time.perf_counter()
    for _ in range(n_random):
        emps = random_team(rng, rng.randint(8, 25))
        res = solver.solve(emps, need, robots)
        v, h = solver.check(res["shifts"], emps, robots)
        c = solver.coverage(res["shifts"], emps, need, robots)
        tot_v += len(v)
        tot_h += h
        tot_need += c["need_hours"]
        tot_cov += c["covered_hours"]
        worst = max(worst, (time.perf_counter() - t0))
    out["random_teams"] = {"teams": n_random, "violations": tot_v, "hours_checked": tot_h,
                           "coverage_pct": round(100 * tot_cov / tot_need, 1),
                           "avg_solve_ms": round(1000 * (time.perf_counter() - t0) / n_random, 1)}
    # the checker itself must catch broken schedules (so "0 违反" means something)
    emps = random_team(random.Random(7), 12)
    res = solver.solve(emps, need, robots)
    caught = 0
    mutations = 0
    mrng = random.Random(9)
    for sh in res["shifts"][:60]:
        for mut in ("avail", "qual", "cap"):
            bad = [dict(x) for x in res["shifts"]]
            b = next(x for x in bad if x == sh)
            if mut == "avail":
                d = next((dd for dd in range(7) if not emps[b["emp"] - 1]["avail"].get(dd)), None)
                if d is None:
                    continue
                b["day"] = d
            elif mut == "qual":
                miss = [s for s in robots if s not in emps[b["emp"] - 1]["qualified"]]
                if not miss:
                    continue
                b["station"] = mrng.choice(miss)
            else:
                bad += [dict(b, emp=e["id"]) for e in emps[:robots[b["station"]] + 1]]
            mutations += 1
            v, _ = solver.check(bad, emps, robots)
            caught += bool(v)
    out["checker_mutation_test"] = {"mutations": mutations, "caught": caught}
    return out


# ---------------------------------------------------------------- 2) payroll
def brute_minutes(start, end, breaks, windows, ot_ok):
    """Independent reference: walk the session second by second."""
    in_s = out_s = 0
    first = min(w[0] for w in windows) if windows else None
    t = start
    while t < end:
        on_break = any(b0 <= t < b1 for b0, b1 in breaks)
        if not on_break:
            if any(w0 <= t < w1 for w0, w1 in windows):
                in_s += 1
            elif first is None or t >= first:
                out_s += 1
        t += timedelta(seconds=1)
    paid = in_s // 60
    extra = out_s // 60
    if windows and extra < payroll.OT_GRACE_MIN:
        extra = 0
    return paid, (extra if ot_ok else 0), (0 if ot_ok else extra)


def eval_payroll(n=500):
    rng = random.Random(34)
    mism = 0
    examples = []
    base = datetime(2026, 12, 14)
    for i in range(n):
        day = base + timedelta(days=rng.randint(0, 6))
        s_h = rng.randint(8, 16)
        e_h = rng.randint(s_h + 2, min(20, s_h + 4))
        windows = [(day + timedelta(hours=s_h), day + timedelta(hours=e_h))] if rng.random() > 0.08 else []
        st = day + timedelta(hours=s_h, minutes=rng.randint(-20, 30), seconds=rng.randint(0, 59))
        en = day + timedelta(hours=e_h, minutes=rng.randint(-30, 45), seconds=rng.randint(0, 59))
        if en <= st:
            en = st + timedelta(minutes=30)
        brk = []
        if rng.random() < 0.6 and (en - st).total_seconds() > 3600:
            b0 = st + timedelta(seconds=rng.randint(600, int((en - st).total_seconds()) - 1200))
            brk = [(b0, b0 + timedelta(minutes=rng.randint(5, 18), seconds=rng.randint(0, 59)))]
        ot_ok = rng.random() < 0.5
        sess = {"start": st, "end": en, "breaks": [list(b) for b in brk]}
        r = payroll.session_pay(sess, windows, ot_ok)
        ref = brute_minutes(st, en, brk, windows, ot_ok)
        got = (r["paid_min"], r["ot_min"], r["ot_pending_min"])
        wage = rng.randint(2000, 4000)
        tot = payroll.settle(wage, [r], [])
        # independent amount: integer cents arithmetic, half-up via integer math (x2 trick)
        num = ref[0] * wage * 2 + ref[1] * wage * 3          # in 1/120 cents
        ref_cents = (num + 60) // 120
        if got != ref or tot["amount_cents"] != ref_cents:
            mism += 1
            if len(examples) < 5:
                examples.append({"got": got, "ref": ref, "cents": tot["amount_cents"], "ref_cents": ref_cents})
    # pinned hand-computed cases
    hand = []
    for minutes, wage, expect in ((61, 2650, 2694), (3, 2610, 131), (1, 2700, 45), (1043, 2600, 45197), (60, 2799, 2799)):
        got = payroll.settle(wage, [{"paid_min": minutes, "ot_min": 0, "ot_pending_min": 0, "open": False}], [])["amount_cents"]
        hand.append({"minutes": minutes, "wage_cents": wage, "expect_cents": expect, "got_cents": got, "ok": got == expect})
    return {"random_sessions": n, "mismatches": mism, "examples": examples, "hand_cases": hand,
            "hand_cases_ok": all(h["ok"] for h in hand)}


# ---------------------------------------------------------------- 3) voice
VOICE_CASES = [
    ("开始上岗", "start"), ("开始上港", "start"), ("我上岗了", "start"), ("开工", "start"), ("开始工作吧", "start"),
    ("上班打卡", "start"), ("帮我打卡上班", "start"), ("开始值班", "start"), ("开始上刚", "start"), ("上岗", "start"),
    ("休息", "break"), ("我要休息一下", "break"), ("暂停一下", "break"), ("歇一会儿", "break"), ("修息", "break"),
    ("开始休息", "break"), ("休息一下吧", "break"),
    ("结束休息", "resume"), ("继续上岗", "resume"), ("休息结束了", "resume"), ("我回来了", "resume"), ("继续工作", "resume"),
    ("结束上岗", "end"), ("下班", "end"), ("我下班了", "end"), ("收工", "end"), ("下班打卡", "end"), ("结束工作", "end"),
    ("下岗", "end"), ("结束上港", "end"),
    ("今天几点上班", "today"), ("今天什么时候上班？", "today"), ("我今天几点上班", "today"), ("今天的班是几点", "today"),
    ("几点上班", "today"), ("今天排班", "today"),
    ("我的排班", "schedule"), ("看看排班", "schedule"), ("这周排班", "schedule"), ("班表", "schedule"), ("我的排版", "schedule"),
    ("本周排班是什么", "schedule"),
    ("本周工资", "pay"), ("工资多少", "pay"), ("结算", "pay"), ("这周工资", "pay"), ("我挣了多少钱", "pay"), ("本周结算", "pay"),
    ("工时", "pay"), ("结帐", "pay"),
    ("上岗多久了", "timer"), ("我上了多久", "timer"), ("工作多久了", "timer"),
    ("培训", "training"), ("去培训", "training"), ("在线培训", "training"), ("我要学习", "training"),
    ("放大字体", "bigger"), ("字大一点", "bigger"), ("大字模式", "bigger"), ("放大", "bigger"), ("字体放大一点", "bigger"),
    ("缩小字体", "smaller"), ("字小一点", "smaller"), ("恢复字体", "smaller"),
    ("高对比", "contrast"), ("高对比度", "contrast"), ("打开高对比", "contrast"), ("看不清", "contrast"),
    ("再说一遍", "repeat"), ("没听清", "repeat"), ("重复一下", "repeat"),
    ("停止朗读", "mute"), ("别说了", "mute"), ("安静", "mute"),
    ("帮助", "help"), ("怎么用", "help"), ("能说什么", "help"), ("有哪些命令", "help"),
    ("退出登录", "logout"), ("退出", "logout"),
    ("你好", None), ("今天天气怎么样", None), ("嗯", None), ("", None), ("不要下班", None), ("别开始上岗", None),
    ("播放音乐", None), ("打开窗户", None),
]


def eval_voice():
    ok = 0
    wrong = []
    for text, want in VOICE_CASES:
        got = voice.parse(text)["intent"]
        if got == want:
            ok += 1
        else:
            wrong.append({"text": text, "want": want, "got": got})
    return {"cases": len(VOICE_CASES), "correct": ok, "accuracy_pct": round(100 * ok / len(VOICE_CASES), 1), "wrong": wrong}


def main():
    t0 = time.time()
    res = {"schedule": eval_schedule(), "payroll": eval_payroll(), "voice": eval_voice()}
    a11y = HERE / "a11y_results.json"
    if a11y.exists():
        res["a11y"] = json.loads(a11y.read_text("utf-8"))
    res["seconds"] = round(time.time() - t0, 1)
    (HERE / "eval_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    s, p, v = res["schedule"], res["payroll"], res["voice"]
    print("演示周：", [(w["week"], w["violations"], w["coverage_pct"]) for w in s["demo_weeks"]])
    print("随机团队：", s["random_teams"])
    print("校验器变异测试：", s["checker_mutation_test"])
    print("结算：", p["random_sessions"], "条随机记录，不一致", p["mismatches"], "；手算用例", p["hand_cases_ok"])
    print("语音：", v["correct"], "/", v["cases"], v["accuracy_pct"], "%", v["wrong"])


if __name__ == "__main__":
    main()
