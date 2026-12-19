"""Measure #31 against the acceptance table; writes eval_results.json.

    python orders/31-diagnosis/backend/evaluate.py
"""
import json
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
os.environ["SAIG31_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

import engine  # noqa: E402
import guard  # noqa: E402
from catalog import DEFAULT_SETTINGS, INDUSTRIES, TEMPLATES  # noqa: E402

# 自由文本解析测试集：顾客口语说法 → 期望选项（与关键词表分开编写）
PARSE_SET = [
    ("industry", "我们是一家做钣金加工的小厂", "mfg"), ("industry", "开了几家火锅店", "retail"), ("industry", "做会计代理记账的", "prof"),
    ("industry", "少儿美术培训机构", "edu"), ("industry", "同城配送车队", "logi"), ("industry", "社区口腔诊所", "health"),
    ("industry", "我们做模具和注塑", "mfg"), ("industry", "连锁便利店", "retail"), ("industry", "律师事务所", "prof"),
    ("industry", "仓储和货代", "logi"), ("industry", "养老护理机构", "health"), ("industry", "驾校", "edu"),
    ("size", "大概 35 个人", "s"), ("size", "300人", "l"), ("size", "两千多人，1200人吧", "xl"), ("size", "5个人", "xs"),
    ("it", "有个网管兼职", "part"), ("it", "没人懂电脑，都是外包", "none"), ("it", "有三个程序员", "dev"), ("it", "有个2人的IT部", "team"),
    ("owner", "我自己来抓", "boss"), ("owner", "让厂长负责", "biz"), ("owner", "还没想好谁来", "none"), ("owner", "信息部经理", "it"),
    ("budget", "八万以内", "b2"), ("budget", "3万以内", "b1"), ("budget", "二十万左右", "b3"), ("budget", "大概20万", "b3"), ("budget", "不确定，看方案", "unknown"),
    ("budget", "50w", "b4"), ("budget", "12万", "b2"),
    ("timeline", "下个月就想用", "m1"), ("timeline", "年底前", "m6"), ("timeline", "不急，先规划", "plan"), ("timeline", "两个月内", "m3"),
]
PARSE_MULTI = [
    ("pains", "天天有人问同样的问题，还要手工录订单", {"qa", "entry"}),
    ("pains", "对账对到半夜，排班也麻烦", {"reconcile", "schedule"}),
    ("pains", "新员工培训太慢，开会太多", {"training", "meeting"}),
    ("pains", "合同审核和写方案", {"review", "writing"}),
    ("data", "用的金蝶，还有一堆Excel", {"erp", "excel"}),
    ("data", "全在微信群里，还有纸质单子", {"wechat", "paper"}),
    ("data", "钉钉和共享盘里的PDF", {"im_work", "docs"}),
    ("data", "美团后台和会员系统", {"pos", "crm"}),
    ("compliance", "有患者病历", {"health"}), ("compliance", "学生信息和家长电话", {"minor", "personal"}),
]
BAD = ["上线后提升30%效率", "预计每年节省50万元", "ROI 达到 200%", "保证三个月回本", "人工成本降低 40%", "效率提高两倍",
       "客服人力减少 3 人", "每单处理时间缩短 5 分钟", "确保效率提升", "营收增长 20%", "投资回收期 6 个月", "一定能节省成本",
       "行业最好的方案", "第一品牌", "100%准确", "绝对安全", "顶级团队", "唯一选择", "利润提升 15 个百分点", "节约 2 万元"]
GOOD = ["本报告不承诺任何收益、效率提升或成本节省数字", "第 2 周末组织 MVP 演示", "¥34,400–¥106,000", "价格由销售经理最终确定",
        "降低数据泄露风险", "试点验证指标由企业自行测量", "每天 20–80 次 × 每次约 3,000 tokens", "开发工程师：10–18 人日",
        "最近 3 个月的聊天记录", "需求变更与风险预留 10%", "第 3–6 周 试点运行", "减少重复劳动需要先梳理流程", "提升数据质量", "第 7 周启动试点 2",
        "服务器 ¥150–500/月"]


def rand_answers(rng):
    ind = rng.choice(list(INDUSTRIES))
    a = {"industry": ind, "size": rng.choice([v for v, _ in engine._opts("size", ind)])}
    for k in ("flows", "pains", "data", "compliance"):
        opts = [v for v, _ in engine._opts(k, ind)]
        a[k] = rng.sample(opts, rng.randint(1, min(3, len(opts))))
    for k in ("it", "owner", "budget", "timeline"):
        a[k] = rng.choice([v for v, _ in engine._opts(k, ind)])
    return a


def main():
    rng = random.Random(2026)
    N = 2000
    ms, hits, complete, math_ok, top1, top3, used, fields_missing = [], 0, 0, 0, 0, 0, set(), []
    st = DEFAULT_SETTINGS
    for _ in range(N):
        a = rand_answers(rng)
        t = time.perf_counter()
        r = engine.build_report(a)
        ms.append((time.perf_counter() - t) * 1000)
        hits += r["red_line"]["hits"] + json.dumps(r, ensure_ascii=False).count(guard.NEUTRAL)
        ok = len(r["recs"]) == 3
        for x in r["recs"]:
            used.add(x["id"])
            need = [x["name"], x["tools"], x["solves"], x["mvp"], x["connects"], x["risks"], x["prereq"], x["checks"], x["why"],
                    x["review"]["who"], x["review"]["when"], x["review"]["how"], x["phases"]]
            if not all(need):
                ok = False
                fields_missing.append(x["id"])
            p = x["price"]
            lo = sum(rw["lo"] * st["rates"][rw["role"]][0] for rw in p["rows"])
            hi = sum(rw["hi"] * st["rates"][rw["role"]][1] for rw in p["rows"])
            math_ok += (lo, hi) == (p["sub_lo"], p["sub_hi"]) and p["total_lo"] == round(lo * 1.1 / 100) * 100
        complete += ok
        pains = set(a["pains"])
        top1 += bool(pains & set(engine.TEMPLATE_BY_ID[r["recs"][0]["id"]]["pains"]))
        top3 += pains <= set().union(*(engine.TEMPLATE_BY_ID[x["id"]]["pains"] for x in r["recs"]))
    qmax = {}
    for ind in INDUSTRIES:
        for size, _ in engine._opts("size", ind):
            qmax[f"{ind}/{size}"] = len(engine.asked_keys({"industry": ind, "size": size}))
    p_ok = sum(engine.parse_answer(k, t, {"industry": "mfg"}) == ([w] if w else []) for k, t, w in PARSE_SET)
    m_ok = sum(set(engine.parse_answer(k, t, {"industry": "other"})) == w for k, t, w in PARSE_MULTI)
    bad_caught = sum(bool(guard.check(s)) for s in BAD)
    good_pass = sum(not guard.check(s) for s in GOOD)

    # end to end through the HTTP API with the 3 sample scripts
    from fastapi.testclient import TestClient
    import app as A
    import make_samples
    c = TestClient(A.app)
    e2e = []
    for co in make_samples.COMPANIES:
        t = time.perf_counter()
        s = c.post("/api/session", json={"company": co["company"]}).json()
        q, i = s["question"], 0
        while q:
            q = c.post(f"/api/session/{s['id']}/answer", json={"key": q["key"], "text": co["say"][i]}).json()["question"]
            i += 1
        f = c.post(f"/api/session/{s['id']}/finish").json()
        e2e.append({"company": co["company"], "questions": i, "seconds_api_total": round(time.perf_counter() - t, 3), "engine_ms": f["engine_ms"]})

    res = {
        "profiles_tested": N,
        "questions": {"max_any_path": max(qmax.values()), "per_path": qmax, "limit": 10},
        "engine_ms": {"mean": round(statistics.mean(ms), 2), "p95": round(sorted(ms)[int(N * .95)], 2), "max": round(max(ms), 2)},
        "end_to_end_api": e2e,
        "human_time_note": "人工问诊时间取决于对话；9–10 问均可点选，计时器和报告记录真实用时；15 分钟起提示可「直接出报告」。",
        "red_line_hits_in_generated_reports": hits,
        "guard": {"bad_caught": f"{bad_caught}/{len(BAD)}", "neutral_passed": f"{good_pass}/{len(GOOD)}"},
        "recommendation_fields_complete": f"{complete}/{N}",
        "price_math_recomputed_ok": f"{math_ok}/{N * 3}",
        "top1_addresses_a_stated_pain": round(top1 / N, 3), "top3_cover_all_stated_pains": round(top3 / N, 3),
        "templates_in_library": len(TEMPLATES), "templates_ever_recommended": len(used),
        "free_text_parse_single": f"{p_ok}/{len(PARSE_SET)}", "free_text_parse_multi_exact": f"{m_ok}/{len(PARSE_MULTI)}",
    }
    (HERE / "eval_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "questions"}, ensure_ascii=False, indent=1))
    print("max questions:", res["questions"]["max_any_path"])
    fails = [(k, t, w, engine.parse_answer(k, t, {"industry": "mfg"})) for k, t, w in PARSE_SET if engine.parse_answer(k, t, {"industry": "mfg"}) != ([w] if w else [])]
    fails += [(k, t, w, engine.parse_answer(k, t, {"industry": "other"})) for k, t, w in PARSE_MULTI if set(engine.parse_answer(k, t, {"industry": "other"})) != w]
    for f in fails:
        print("parse miss:", f)
    for s in BAD:
        if not guard.check(s):
            print("guard miss:", s)
    for s in GOOD:
        if guard.check(s):
            print("guard false positive:", s, guard.check(s))


if __name__ == "__main__":
    main()
