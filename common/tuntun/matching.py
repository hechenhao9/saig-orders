"""#15 需求匹配：先按主人预设硬性筛，再按 距离(校园路网)/空闲/意愿/信用 加权排序；每轮最多问 3 个，没人接逐轮扩大半径。"""
from __future__ import annotations

import random
import zlib
from datetime import datetime

from . import world

DEFAULT_WEIGHTS = {"distance": 0.35, "free": 0.25, "willing": 0.20, "credit": 0.20}
ROUND_RADIUS = [700, 1400, 99999]  # 第 1/2/3+ 轮：候选人到取货点的步行距离上限（米）
PER_ROUND = 3
ONLINE_BONUS = 8  # 此刻有真人在线的同学能马上回复，略微优先
MAX_ROUNDS = 5
REASON_CN = {"self": "发单人自己", "blocked": "互相拉黑", "type": "不接这类单", "fee": "跑腿费低于 TA 的最低要求",
             "busy": "现在在上课", "active": "手上单子已满", "quiet": "已到 TA 设的休息时间", "far": "超出 TA 愿意走的距离",
             "paused": "暂停接单", "asked": "前几轮已经问过", "radius": "本轮半径外，下一轮再问", "low_credit": "信用分低于 40"}


def hour_of(t: datetime) -> float:
    return t.hour + t.minute / 60


def free_ratio(st: dict, start: datetime, end: datetime) -> float:
    """[start, end] 之间没课的比例（按 15 分钟采样课表）。"""
    if end <= start:
        return 0.0 if world.busy_at(st, hour_of(start), start.weekday()) else 1.0
    n = free = 0
    t = start
    from datetime import timedelta
    while t <= end and n < 64:
        n += 1
        free += 0 if world.busy_at(st, hour_of(t), t.weekday()) else 1
        t += timedelta(minutes=15)
    return free / max(1, n)


def evaluate(st: dict, card: dict, requester: dict, now: datetime, credit: float, active: int,
             asked: set, weights: dict, accept_rate: float, online: bool = False) -> dict:
    loc = st.get("_loc") or world.where_now(st, hour_of(now), now.weekday())
    to_pick = world.walk(loc, card["pickup"])
    total = to_pick + world.walk(card["pickup"], card["dropoff"])
    deadline = datetime.fromisoformat(card["deadline"])
    r = st["rules"]
    why_not = None
    if st["id"] == requester["id"]:
        why_not = "self"
    elif requester["id"] in st["guard"]["blocked"] or st["id"] in requester["guard"]["blocked"]:
        why_not = "blocked"
    elif not r.get("accept_offers", True):
        why_not = "paused"
    elif card["type"] not in r["types"]:
        why_not = "type"
    elif card["fee"] < r["min_fee"]:
        why_not = "fee"
    elif world.busy_at(st, hour_of(now), now.weekday()):
        why_not = "busy"
    elif active >= r["max_active"]:
        why_not = "active"
    elif hour_of(now) >= r["quiet_after"] or hour_of(now) < 7:
        why_not = "quiet"
    elif total > r["max_walk"]:
        why_not = "far"
    elif credit < 40:
        why_not = "low_credit"
    elif st["id"] in asked:
        why_not = "asked"
    d = max(0.0, 1 - total / 2000) * 100
    f = free_ratio(st, now, deadline) * 100
    pref = 1.0 if card["type"] == r["types"][0] else 0.7
    margin = min(1.0, card["fee"] / max(1, 2 * r["min_fee"]))
    w = (0.5 * accept_rate + 0.3 * pref + 0.2 * margin) * 100
    c = credit
    W = weights
    score = W["distance"] * d + W["free"] * f + W["willing"] * w + W["credit"] * c + (ONLINE_BONUS if online else 0)
    bits = [f"在{loc}，到{card['pickup']}{int(to_pick)}米、全程{int(total)}米" + ("（顺路）" if to_pick < 400 else ""),
            "接下来到截止都没课" if f >= 99 else f"截止前{int(f)}%时间有空",
            f"常接“{card['type']}”" if pref == 1 else f"也接“{card['type']}”",
            f"过去接单率{accept_rate:.0%}", f"信用{c:.0f}"] + (["此刻在线、能马上回复"] if online else [])
    return {"id": st["id"], "name": st["name"], "tuntun": st["tuntun"], "loc": loc, "to_pickup": to_pick, "walk": total,
            "parts": {"distance": round(d, 1), "free": round(f, 1), "willing": round(w, 1), "credit": round(c, 1)},
            "score": round(score, 1), "why_not": why_not, "why_not_cn": REASON_CN.get(why_not), "reason": "，".join(bits)}


def rank(students: list[dict], card: dict, requester: dict, now: datetime, credits: dict, actives: dict,
         asked: set, weights: dict, accept_rates: dict, online: set | None = None) -> list[dict]:
    ev = [evaluate(s, card, requester, now, credits.get(s["id"], 60), actives.get(s["id"], 0), asked, weights,
                   accept_rates.get(s["id"], s["willing"]), s["id"] in (online or ())) for s in students]
    ev.sort(key=lambda e: (e["why_not"] is not None, -e["score"]))
    return ev


def pick_round(ranked: list[dict], round_no: int) -> tuple[list[dict], list[dict]]:
    radius = ROUND_RADIUS[min(round_no, len(ROUND_RADIUS)) - 1]
    ok = [e for e in ranked if e["why_not"] is None]
    inside = [e for e in ok if e["to_pickup"] <= radius]
    chosen = inside[:PER_ROUND]
    if not chosen and round_no >= 2:
        chosen = ok[:PER_ROUND]
    return chosen, ok


# ---------------------------------------------------------------- 模拟主人（只在没有真人登录这个身份时用）
def sim_accept(st: dict, card: dict, task_id: str, walk: float, seed_extra: str = "") -> bool:
    rnd = random.Random(zlib.crc32(f"{task_id}:{st['id']}:{seed_extra}".encode()))
    p = st["willing"] * (0.6 + 0.4 * min(1.0, card["fee"] / max(1, 2 * st["rules"]["min_fee"]))) * max(0.25, 1 - walk / 3000)
    return rnd.random() < p


def simulate_request(students, card, requester, now, credits, weights, accept_rates, task_id, strategy="smart") -> dict:
    """不发消息，只模拟一条求助要问几轮（用于 10 条测试和权重调参）。"""
    asked: set = set()
    rounds = []
    rnd = random.Random(zlib.crc32(task_id.encode()))
    for rno in range(1, MAX_ROUNDS + 1):
        ranked = rank(students, card, requester, now, credits, {}, asked, weights, accept_rates)
        if strategy == "random":
            pool = [e for e in ranked if e["why_not"] not in ("self", "asked")]
            rnd.shuffle(pool)
            chosen = pool[:PER_ROUND]
        else:
            chosen, _ = pick_round(ranked, rno)
        if not chosen:
            break
        acc = None
        for e in chosen:
            asked.add(e["id"])
            st = next(s for s in students if s["id"] == e["id"])
            if e["why_not"] is None and sim_accept(st, card, task_id, e["walk"]):
                acc = acc or e
        rounds.append({"round": rno, "asked": [{"id": e["id"], "name": e["name"], "score": e["score"], "reason": e["reason"]} for e in chosen],
                       "accepted": acc["id"] if acc else None})
        if acc:
            return {"ok": True, "rounds": rno, "detail": rounds, "helper": acc}
    return {"ok": False, "rounds": len(rounds), "detail": rounds, "helper": None}
