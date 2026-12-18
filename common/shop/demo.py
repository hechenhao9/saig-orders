"""模拟数据：30 天订单流水、天气、会员（全部 demo=1，后台一键清除，换成真实经营数据）。

Deterministic (seeded) so screenshots and tests are reproducible. Every number is simulated; nothing here is a
real customer or a real review.
"""
from __future__ import annotations

import json
import random
import secrets
import time
from datetime import date, datetime, timedelta

from . import db

SURNAMES = "王李张刘陈杨黄赵吴周徐孙胡朱高林何郭马罗梁宋郑谢韩唐冯于董萧程曹袁邓许傅沈曾彭吕苏卢蒋蔡贾丁魏薛叶阎余潘杜戴夏钟汪田任姜范方石姚谭廖邹熊金陆郝孔白崔康毛邱秦江史顾侯邵孟龙万段雷钱汤尹黎易常武乔贺赖龚文"
WEATHER = ["晴", "多云", "阴", "小雨", "大雨"]
# simulated demand effect of weather on dine-in traffic (used only to generate the demo history)
W_EFFECT = {"晴": 1.0, "多云": 1.0, "阴": 0.96, "小雨": 0.85, "大雨": 0.68}


def _day_ts(d: date, hour: float) -> float:
    return time.mktime(datetime(d.year, d.month, d.day).timetuple()) + hour * 3600


def make_weather(days: int, end: date, rng: random.Random) -> dict[str, dict]:
    out = {}
    prev = "晴"
    for i in range(days):
        d = end - timedelta(days=days - 1 - i)
        r = rng.random()
        kind = prev if r < 0.45 else rng.choices(WEATHER, [30, 25, 20, 17, 8])[0]
        prev = kind
        tmax = round(rng.uniform(6, 14) - (3 if kind in ("小雨", "大雨") else 0), 1)
        precip = {"小雨": rng.uniform(1, 9), "大雨": rng.uniform(15, 40)}.get(kind, 0.0)
        out[d.isoformat()] = {"kind": kind, "tmax": tmax, "tmin": round(tmax - rng.uniform(4, 8), 1),
                              "precip": round(precip, 1)}
    return out


def seed(days: int = 30, members: int = 160, end: date | None = None, rng_seed: int = 17) -> dict:
    """Fill the database with simulated history ending yesterday. Safe to call twice (does nothing the second time)."""
    db.init()
    if db.q1("SELECT 1 FROM orders WHERE demo=1 LIMIT 1"):
        return {"skipped": True}
    rng = random.Random(rng_seed)
    end = end or (date.today() - timedelta(days=1))
    start = end - timedelta(days=days - 1)
    menu = {m["name"]: m for m in db.menu()}
    weather = make_weather(days, end, rng)
    for d, w in weather.items():
        db.x("INSERT OR REPLACE INTO weather VALUES(?,?,?,?,?,?)", d, w["kind"], w["tmax"], w["tmin"], w["precip"],
             "模拟")

    # members join over the 60 days before `end`; regulars visit more often
    mem = []
    for i in range(members):
        join_day = end - timedelta(days=rng.randint(0, 59))
        nick = rng.choice(SURNAMES) + rng.choice(["先生", "女士", "老师", "师傅", "同学", "阿姨", "叔"])
        consent = {"店内消息": int(rng.random() < 0.85), "短信": int(rng.random() < 0.35),
                   "微信服务通知": int(rng.random() < 0.3)}
        bday = f"{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        phone = f"1{rng.choice('3578')}{rng.randint(0, 9)}****{rng.randint(1000, 9999)}" if consent["短信"] else ""
        mid = db.x("""INSERT INTO members(nickname,phone,birthday,consent,token,points,status,join_ts,demo)
                      VALUES(?,?,?,?,?,0,'会员',?,1)""", nick, phone, bday, json.dumps(consent, ensure_ascii=False),
                   secrets.token_urlsafe(12), _day_ts(join_day, rng.uniform(11, 20)))
        freq = rng.choices([0.02, 0.06, 0.12, 0.25], [30, 35, 25, 10])[0]  # visits per day
        mem.append({"id": mid, "join": join_day, "freq": freq})
    # a few members have already left (one-tap quit) to show the quit flow in the stats
    for m in rng.sample(mem, 6):
        db.x("UPDATE members SET status='已退出', consent='{}', phone='', quit_ts=? WHERE id=?",
             _day_ts(end - timedelta(days=rng.randint(0, 10)), 15), m["id"])
        m["quit"] = True

    mains = [("鱼籽炸酱面", 46), ("双份鱼籽炸酱面", 12), ("牛肉炸酱面", 13), ("素炸酱面", 8), ("儿童小份炸酱面", 4),
             ("单人套餐", 12), ("双人套餐", 5)]
    sides = [("凉拌黄瓜", 10), ("卤蛋", 22), ("卤豆干", 8), ("凉拌海带丝", 6), ("加鱼籽", 7), ("加面", 6),
             ("加煎蛋", 6), ("酸梅汤", 14), ("绿豆汤", 6), ("豆奶", 5)]
    tables = [t["name"] for t in db.tables()]
    n_orders = 0
    for i in range(days):
        d = start + timedelta(days=i)
        w = weather[d.isoformat()]
        base = 118 if d.weekday() < 5 else 158
        if d.weekday() == 4:
            base = 132
        n = int(rng.gauss(base * W_EFFECT[w["kind"]], 8))
        seq = 0
        active_members = [m for m in mem if m["join"] <= d and not m.get("quit")]
        for _ in range(n):
            seq += 1
            hour = rng.choice([rng.uniform(10.6, 13.9), rng.uniform(10.6, 13.9), rng.uniform(16.6, 20.4)])
            ts = _day_ts(d, hour)
            items = {}
            people = rng.choices([1, 2, 3], [62, 30, 8])[0]
            for _p in range(people):
                nm = rng.choices([a for a, _ in mains], [b for _, b in mains])[0]
                items[nm] = items.get(nm, 0) + 1
            for _s in range(rng.choices([0, 1, 2], [45, 40, 15])[0]):
                nm = rng.choices([a for a, _ in sides], [b for _, b in sides])[0]
                items[nm] = items.get(nm, 0) + 1
            total = sum(menu[k]["price"] * q for k, q in items.items())
            mid = None
            if active_members and rng.random() < 0.42:
                cand = rng.choices(active_members, [m["freq"] for m in active_members])[0]
                mid = cand["id"]
            mode = "打包" if rng.random() < 0.22 else "堂食"
            tbl = "外卖窗口" if mode == "打包" else rng.choice(tables[:-1])
            oid = db.x("""INSERT INTO orders(no,table_name,mode,status,total,discount,pay,member_id,paid,source,
                          scan_ts,created_ts,kitchen_ack_ts,done_ts,demo) VALUES(?,?,?,?,?,?,?,?,1,?,?,?,?,?,1)""",
                       f"{d.strftime('%m%d')}-{seq:03d}", tbl, mode, "已完成", total, 0, total, mid,
                       rng.choice(["扫码", "扫码", "扫码", "柜台"]), ts - rng.uniform(30, 90), ts,
                       ts + rng.uniform(1, 4), ts + rng.uniform(300, 720))
            for k, q in items.items():
                db.conn().execute("INSERT INTO order_items VALUES(?,?,?,?,?)", (oid, menu[k]["id"], k, menu[k]["price"], q))
            if mid:
                pts = total // 100
                db.conn().execute("INSERT INTO points_log VALUES(?,?,?,?,?)", (mid, pts, "消费积分", oid, ts))
                db.conn().execute("INSERT INTO visits VALUES(?,?,?,?)", (mid, oid, ts, total))
                db.conn().execute("UPDATE members SET points=points+? WHERE id=?", (pts, mid))
            n_orders += 1
        db.conn().commit()
    db.put("demo_seeded", {"start": start.isoformat(), "end": end.isoformat(), "orders": n_orders,
                           "members": members})
    return {"orders": n_orders, "members": members, "start": start.isoformat(), "end": end.isoformat()}


def purge() -> dict:
    """Remove every simulated row so the owner starts with real data only."""
    c = db.conn()
    with db.LOCK:
        demo_orders = [r[0] for r in c.execute("SELECT id FROM orders WHERE demo=1")]
        demo_members = [r[0] for r in c.execute("SELECT id FROM members WHERE demo=1")]
        for oid in demo_orders:
            c.execute("DELETE FROM order_items WHERE order_id=?", (oid,))
        c.execute("DELETE FROM orders WHERE demo=1")
        for mid in demo_members:
            for t in ("points_log", "visits", "coupons", "messages"):
                c.execute(f"DELETE FROM {t} WHERE member_id=?", (mid,))
        c.execute("DELETE FROM members WHERE demo=1")
        c.execute("DELETE FROM weather WHERE source='模拟'")
        c.execute("DELETE FROM settings WHERE key='demo_seeded'")
        c.commit()
    db.emit("demo_purged", {})
    return {"orders": len(demo_orders), "members": len(demo_members)}
