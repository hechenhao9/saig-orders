"""#14 互评与信用：公开参数 RULES 就是计算用的那一份（规则页直接读它，并在浏览器里独立复算核对）。

信用分只在本互助场景内使用，不对外提供任何接口或导出。
"""
from __future__ import annotations

import math
import random
import time
from collections import defaultdict

RULES = {
    "version": "1.0",
    "base": 60,
    "rating": {"weight": 12, "prior_mean": 4.0, "prior_n": 5,
               "desc": "收到的有效评价做贝叶斯平均（先放 5 条 4 星打底，评价少的人不会因为一两条就暴涨暴跌）；平均分每比 4 星高 1 星 +12，低 1 星 -12"},
    "fulfill": {"weight": 20, "pivot": 0.8, "desc": "履约率 = 按约完成 ÷（按约完成 + 自己取消 + 接了没做 + 争议判自己责任）；履约率 100% 得 +20，80% 得 0，再低继续扣，最多扣 40"},
    "on_time": {"weight": 5, "pivot": 0.8, "desc": "当帮手时准时送达的比例，100% 得 +5，80% 得 0，最多扣 10"},
    "volume": {"per_ln": 2.0, "cap": 8, "desc": "完成单数带来的经验分 = 2 × ln(1 + 完成单数)，最多 +8"},
    "dispute_lost": {"each": -6, "desc": "每次争议被判为自己责任 -6"},
    "clip": [0, 100],
    "farming": {
        "pair_repeat": {"min_count": 4, "window_days": 7, "keep_first": 1,
                        "desc": "同两人 7 天内反复互评：两人之间有 4 单以上互给 5 星，只保留第一单的评价，其余不计"},
        "ring": {"min_edges": 2, "max_len": 4, "window_days": 10,
                 "desc": "小团体环形互评：A→B→C(→D)→A 每条边在 10 天内都有 2 次以上 5 星，环上评价全部不计"},
        "new_burst": {"max_orders": 2, "min_count": 3, "window_hours": 24,
                      "desc": "新号集中好评：24 小时内收到 3 条以上来自“历史单数 ≤2 的新号”的 5 星，这些评价不计"},
        "instant": {"speed_m_per_min": 160,
                    "desc": "秒完成：从接单到确认收到的时间，比按 160 米/分钟（快跑）走完全程还短，评价不计"},
        "tiny_fee": {"max_fee": 1, "min_count": 3,
                     "desc": "零成本刷单：同两人之间 3 单以上跑腿费 ≤1 积分且都是 5 星，评价不计"},
    },
}
DAY = 86400


def _fake_names(n, rnd):
    return [f"new{i}" for i in range(1, n + 1)]


def simulate_orders(students: list[dict], seed: int = 14, n_normal: int = 240) -> list[dict]:
    """生成模拟历史订单（可复现）。包含正常单、取消、超时、争议，以及 5 类刷分样本。"""
    from . import world
    rnd = random.Random(seed)
    ids = [s["id"] for s in students]
    by = {s["id"]: s for s in students}
    now = time.time()
    orders = []
    reliab = {i: rnd.uniform(0.7, 1.0) for i in ids}
    reliab["xie"] = 0.55  # 一个不太靠谱的同学
    for f in ("zhou", "su", "tang", "qin", "bai", "fang", "gu", "xia", "he"):
        reliab[f] = 0.68  # 刷分的人本身履约一般，刷分才显得“好看”
    reliab["du"] = 0.62

    def add(req, hlp, fee, dist, minutes, outcome, ts, r_req=None, r_hlp=None, on_time=True, tag="normal"):
        orders.append({"id": f"h{len(orders) + 1:04d}", "requester": req, "helper": hlp, "fee": fee, "distance": dist,
                       "minutes": minutes, "outcome": outcome, "ts": ts, "on_time": on_time, "tag": tag,
                       "ratings": [r for r in [
                           {"rater": req, "ratee": hlp, "score": r_req} if r_req else None,
                           {"rater": hlp, "ratee": req, "score": r_hlp} if r_hlp else None] if r]})

    for _ in range(n_normal):
        req, hlp = rnd.sample(ids, 2)
        a = by[req]["building"]
        p = rnd.choice(world.CANTEENS + ["快递站", "文印店", "超市"])
        dist = world.walk(p, a) + world.walk(by[hlp]["building"], p)
        fee = max(2, round(3 + dist / 350 + rnd.uniform(-1, 2)))
        ts = now - rnd.uniform(1, 30) * DAY
        x = rnd.random()
        rel = reliab[hlp]
        if x < rel:
            minutes = dist / rnd.uniform(55, 85) + rnd.uniform(3, 15)
            on_time = rnd.random() < rel + 0.1
            sc = min(5, max(1, round(rnd.gauss(4.4 if on_time else 3.2, 0.6))))
            add(req, hlp, fee, dist, round(minutes, 1), "completed", ts, sc, min(5, max(3, round(rnd.gauss(4.6, 0.5)))), on_time)
        elif x < rel + (1 - rel) * 0.5:
            add(req, hlp, fee, dist, None, "helper_cancel", ts, None, None, False)
        elif x < rel + (1 - rel) * 0.8:
            add(req, hlp, fee, dist, None, "no_show", ts, rnd.choice([1, 2]), None, False)
        else:
            add(req, hlp, fee, dist, None, "dispute_helper", ts, 1, None, False)
    # —— 刷分样本 1：同两人反复互评（周屿 ↔ 苏沐）
    for k in range(6):
        ts = now - 2 * DAY + k * 3600 * 5
        add("zhou", "su", 3, 600, 25, "completed", ts, 5, 5, True, "pair_repeat") if k % 2 == 0 else \
            add("su", "zhou", 3, 600, 25, "completed", ts, 5, 5, True, "pair_repeat")
    # —— 2：小团体环形互评（顾北 → 夏栀 → 何苗 → 顾北）
    ring = ["gu", "xia", "he"]
    for k in range(2):
        for i in range(3):
            a, b = ring[i], ring[(i + 1) % 3]
            add(b, a, 4, 700, 30, "completed", now - (5 - k) * DAY + i * 3600, None, None, True, "ring")
            orders[-1]["ratings"] = [{"rater": a, "ratee": b, "score": 5}]
    # —— 3：新号集中好评（5 个新号 6 小时内给唐果 5 星）
    for i, nn in enumerate(_fake_names(5, rnd)):
        add(nn, "tang", 2, 500, 20, "completed", now - DAY + i * 3600, 5, None, True, "new_burst")
    # —— 4：秒完成（秦川：1400 米的单 3 分钟就确认）
    for k in range(4):
        add(rnd.choice(["wen", "meng", "cheng"]), "qin", 6, 1400, 3, "completed", now - (3 + k) * DAY, 5, 5, True, "instant")
    # —— 5：零成本刷单（白露 ↔ 方舟 1 积分 5 单）
    for k in range(5):
        add("fang", "bai", 1, 300, 15, "completed", now - (8 + k) * DAY, 5, 5, True, "tiny_fee")
    orders.sort(key=lambda o: o["ts"])
    return orders


def detect(orders: list[dict], rules: dict = RULES) -> dict:
    """返回 {rating_key: [reason,...]} 以及按类别的线索列表。rating_key = f"{order_id}:{rater}" """
    F = rules["farming"]
    flags: dict[str, list[str]] = defaultdict(list)
    cases: dict[str, list[dict]] = defaultdict(list)
    five = []
    for o in orders:
        for r in o["ratings"]:
            if r["score"] == 5:
                five.append((o, r))
    # 1 同两人反复互评：7 天内两人之间 ≥4 单且都有 5 星（两个方向都出现过）
    pair = defaultdict(list)
    for o, r in five:
        pair[tuple(sorted((r["rater"], r["ratee"])))].append((o, r))
    W = F["pair_repeat"]["window_days"] * DAY
    for k, lst in pair.items():
        lst.sort(key=lambda x: x[0]["ts"])
        for i in range(len(lst)):
            win = [x for x in lst if 0 <= x[0]["ts"] - lst[i][0]["ts"] <= W]
            oids = list(dict.fromkeys(o["id"] for o, _ in win))
            dirs = {(r["rater"], r["ratee"]) for _, r in win}
            if len(oids) >= F["pair_repeat"]["min_count"] and len(dirs) == 2:
                keep = set(oids[:F["pair_repeat"]["keep_first"]])
                for o, r in win:
                    if o["id"] not in keep:
                        flags[f"{o['id']}:{r['rater']}"].append("pair_repeat")
                cases["pair_repeat"].append({"who": list(k), "count": len(oids), "orders": oids})
                break
    # 2 环形
    edge = defaultdict(list)
    for o, r in five:
        edge[(r["rater"], r["ratee"])].append((o, r))
    RW = F["ring"]["window_days"] * DAY
    me = F["ring"]["min_edges"]

    def dense(l):
        t = sorted(o["ts"] for o, _ in l)
        return any(t[i + me - 1] - t[i] <= RW for i in range(len(t) - me + 1))
    strong = {e for e, l in edge.items() if len(l) >= me and dense(l)}
    adj = defaultdict(set)
    for a, b in strong:
        adj[a].add(b)
    found = set()
    for a in list(adj):
        stack = [(a, [a])]
        while stack:
            u, path = stack.pop()
            for v in adj[u]:
                if v == a and len(path) >= 3:
                    cyc = tuple(path)
                    key = tuple(sorted(cyc))
                    if key not in found:
                        found.add(key)
                        es = [(cyc[i], cyc[(i + 1) % len(cyc)]) for i in range(len(cyc))]
                        for e in es:
                            for o, r in edge[e]:
                                flags[f"{o['id']}:{r['rater']}"].append("ring")
                        cases["ring"].append({"who": list(cyc), "count": sum(len(edge[e]) for e in es)})
                elif v not in path and len(path) < F["ring"]["max_len"]:
                    stack.append((v, path + [v]))
    # 3 新号集中好评
    n_orders = defaultdict(int)
    for o in orders:
        n_orders[o["requester"]] += 1
        n_orders[o["helper"]] += 1
    recv = defaultdict(list)
    for o, r in five:
        if n_orders[r["rater"]] <= F["new_burst"]["max_orders"]:
            recv[r["ratee"]].append((o, r))
    for who, lst in recv.items():
        lst.sort(key=lambda x: x[0]["ts"])
        for i in range(len(lst)):
            win = [x for x in lst if 0 <= x[0]["ts"] - lst[i][0]["ts"] <= F["new_burst"]["window_hours"] * 3600]
            if len(win) >= F["new_burst"]["min_count"]:
                for o, r in win:
                    if "new_burst" not in flags[f"{o['id']}:{r['rater']}"]:
                        flags[f"{o['id']}:{r['rater']}"].append("new_burst")
                cases["new_burst"].append({"who": [who], "count": len(win), "raters": [r["rater"] for _, r in win]})
                break
    # 4 秒完成
    sp = F["instant"]["speed_m_per_min"]
    inst = defaultdict(int)
    for o in orders:
        if o["outcome"] == "completed" and o.get("minutes") is not None and o["minutes"] < o["distance"] / sp:
            for r in o["ratings"]:
                flags[f"{o['id']}:{r['rater']}"].append("instant")
            inst[o["helper"]] += 1
    for who, c in inst.items():
        cases["instant"].append({"who": [who], "count": c})
    # 5 零成本刷单
    tiny = defaultdict(list)
    for o, r in five:
        if o["fee"] <= F["tiny_fee"]["max_fee"]:
            tiny[tuple(sorted((o["requester"], o["helper"])))].append((o, r))
    for k, lst in tiny.items():
        if len({o["id"] for o, _ in lst}) >= F["tiny_fee"]["min_count"]:
            for o, r in lst:
                flags[f"{o['id']}:{r['rater']}"].append("tiny_fee")
            cases["tiny_fee"].append({"who": list(k), "count": len({o['id'] for o, _ in lst})})
    return {"flags": dict(flags), "cases": dict(cases)}


def score_all(orders: list[dict], rules: dict = RULES, people: list[str] | None = None, use_detection: bool = True) -> dict:
    det = detect(orders, rules)
    flags = det["flags"] if use_detection else {}
    st = defaultdict(lambda: {"ratings": [], "dropped": [], "done": 0, "fail": 0, "lost": 0, "helper_done": 0, "on_time": 0})
    bad_orders = {k.split(":")[0] for k in flags}
    for o in orders:
        h, q = o["helper"], o["requester"]
        if o["outcome"] == "completed" and o["id"] in bad_orders:
            st[h]["flagged_orders"] = st[h].get("flagged_orders", 0) + 1
            st[q]["flagged_orders"] = st[q].get("flagged_orders", 0) + 1
        elif o["outcome"] == "completed":
            st[h]["done"] += 1
            st[q]["done"] += 1
            st[h]["helper_done"] += 1
            st[h]["on_time"] += 1 if o.get("on_time") else 0
        elif o["outcome"] in ("helper_cancel", "no_show"):
            st[h]["fail"] += 1
        elif o["outcome"] == "dispute_helper":
            st[h]["fail"] += 1
            st[h]["lost"] += 1
        elif o["outcome"] == "dispute_requester":
            st[q]["fail"] += 1
            st[q]["lost"] += 1
        elif o["outcome"] == "requester_cancel":
            st[q]["fail"] += 1
        for r in o["ratings"]:
            k = f"{o['id']}:{r['rater']}"
            (st[r["ratee"]]["dropped"] if k in flags else st[r["ratee"]]["ratings"]).append(
                {"order": o["id"], "from": r["rater"], "score": r["score"], "why": flags.get(k, [])})
    R = rules
    out = {}
    for who in sorted(set(st) | set(people or [])):
        s = st[who]
        items = [{"key": "base", "label": "基础分", "value": R["base"], "calc": f"{R['base']}"}]
        n = len(s["ratings"])
        mean = (R["rating"]["prior_mean"] * R["rating"]["prior_n"] + sum(r["score"] for r in s["ratings"])) / (R["rating"]["prior_n"] + n)
        v = R["rating"]["weight"] * (mean - 4.0)
        items.append({"key": "rating", "label": f"评价：有效 {n} 条，贝叶斯平均 {mean:.2f} 星", "value": round(v, 2),
                      "calc": f"{R['rating']['weight']} × ({mean:.3f} − 4)"})
        tot = s["done"] + s["fail"]
        rate = s["done"] / tot if tot else 1.0
        fw, fp = R["fulfill"]["weight"], R["fulfill"]["pivot"]
        v = max(-2 * fw, min(fw, fw * (rate - fp) / (1 - fp)))
        items.append({"key": "fulfill", "label": f"履约率 {rate:.0%}（完成 {s['done']}，未履约 {s['fail']}）", "value": round(v, 2),
                      "calc": f"{fw} × ({rate:.3f} − {fp}) ÷ {1 - fp:.1f}，限制在 [−{2 * fw}, {fw}]"})
        if s["helper_done"]:
            ot = s["on_time"] / s["helper_done"]
            ow, op = R["on_time"]["weight"], R["on_time"]["pivot"]
            v = max(-2 * ow, min(ow, ow * (ot - op) / (1 - op)))
            items.append({"key": "on_time", "label": f"准时率 {ot:.0%}（帮人 {s['helper_done']} 单）", "value": round(v, 2),
                          "calc": f"{ow} × ({ot:.3f} − {op}) ÷ {1 - op:.1f}"})
        v = min(R["volume"]["cap"], R["volume"]["per_ln"] * math.log(1 + s["done"]))
        items.append({"key": "volume", "label": f"经验：完成 {s['done']} 单" + (f"（{s['flagged_orders']} 单疑似刷分不计）" if s.get("flagged_orders") else ""), "value": round(v, 2), "calc": f"min({R['volume']['cap']}, 2 × ln(1 + {s['done']}))"})
        if s["lost"]:
            items.append({"key": "dispute_lost", "label": f"争议判自己责任 {s['lost']} 次", "value": R["dispute_lost"]["each"] * s["lost"],
                          "calc": f"{R['dispute_lost']['each']} × {s['lost']}"})
        raw = sum(i["value"] for i in items)
        score = round(max(R["clip"][0], min(R["clip"][1], raw)), 1)
        out[who] = {"score": score, "items": items, "fulfill_rate": round(rate, 3), "valid_ratings": n,
                    "dropped": s["dropped"], "raw": s}
    return {"scores": out, "cases": det["cases"], "n_orders": len(orders),
            "n_ratings": sum(len(o["ratings"]) for o in orders), "n_flagged": len(flags)}
