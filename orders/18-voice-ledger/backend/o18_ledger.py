"""账本、日报周报、备料建议。数据全部在本机 data/shop.db（只有店主登录后能看）。

收入有两个来源，分开列、不重复：
  1. 扫码点单（#17 orders 表，自动进账，不用再说）
  2. 口述/手记的收入（没走扫码系统的现金、外卖平台进账、包场等）
支出全部来自口述/手记。
"""
from __future__ import annotations

import io
import json
import math
import random
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

from shop import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, kind TEXT, category TEXT, item TEXT, qty REAL, unit TEXT,
  unit_price INTEGER, amount INTEGER, menu_id INTEGER, source TEXT, raw TEXT DEFAULT '', created_ts REAL,
  demo INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ledger_date ON ledger(date);
CREATE TABLE IF NOT EXISTS ingredients(
  name TEXT PRIMARY KEY, unit TEXT, step REAL, price INTEGER, stock REAL DEFAULT 0, counted_date TEXT, sort INTEGER);
CREATE TABLE IF NOT EXISTS recipes(menu_name TEXT, ingredient TEXT, qty REAL, PRIMARY KEY(menu_name, ingredient));
"""

INGREDIENTS = [  # name, unit, purchase step, typical price (分/unit)
    ("面条", "斤", 5, 300), ("猪肉末", "斤", 1, 1600), ("黄酱", "斤", 1, 1200), ("鱼籽", "斤", 0.5, 6000),
    ("牛肉", "斤", 1, 3800), ("黄瓜", "根", 10, 50), ("豆芽", "斤", 1, 250), ("香菇", "斤", 0.5, 2000),
    ("豆干", "斤", 1, 800), ("鸡蛋", "个", 30, 60), ("海带丝", "斤", 1, 600), ("酸梅汤料", "斤", 0.5, 3000),
    ("绿豆", "斤", 1, 600), ("豆奶", "瓶", 24, 250),
]
RECIPES = {  # per serving; "@菜名" means "one serving of that dish"
    "鱼籽炸酱面": {"面条": 0.3, "猪肉末": 0.08, "黄酱": 0.04, "鱼籽": 0.04, "黄瓜": 0.25, "豆芽": 0.05},
    "双份鱼籽炸酱面": {"面条": 0.3, "猪肉末": 0.08, "黄酱": 0.04, "鱼籽": 0.08, "黄瓜": 0.25, "豆芽": 0.05},
    "牛肉炸酱面": {"面条": 0.3, "猪肉末": 0.08, "黄酱": 0.04, "牛肉": 0.2, "黄瓜": 0.25, "豆芽": 0.05},
    "素炸酱面": {"面条": 0.3, "香菇": 0.06, "豆干": 0.05, "黄酱": 0.05, "黄瓜": 0.25, "豆芽": 0.05},
    "儿童小份炸酱面": {"面条": 0.18, "猪肉末": 0.05, "黄酱": 0.025, "鱼籽": 0.025, "黄瓜": 0.15},
    "单人套餐": {"@鱼籽炸酱面": 1, "@卤蛋": 1, "@酸梅汤": 1},
    "双人套餐": {"@鱼籽炸酱面": 2, "@凉拌黄瓜": 1, "@卤豆干": 1, "@酸梅汤": 2},
    "凉拌黄瓜": {"黄瓜": 1.5}, "卤蛋": {"鸡蛋": 1}, "卤豆干": {"豆干": 0.25}, "凉拌海带丝": {"海带丝": 0.3},
    "加鱼籽": {"鱼籽": 0.04}, "加面": {"面条": 0.15}, "加煎蛋": {"鸡蛋": 1}, "酸梅汤": {"酸梅汤料": 0.03},
    "绿豆汤": {"绿豆": 0.06}, "豆奶": {"豆奶": 1},
}
WEATHER_CLASS = {"晴": "不下雨", "多云": "不下雨", "阴": "不下雨", "小雨": "小雨", "中雨": "大雨", "大雨": "大雨",
                 "暴雨": "大雨", "雪": "大雨", "小雪": "小雨"}
WEATHER_KINDS = ["晴", "多云", "阴", "小雨", "大雨", "雪"]
MAIN_CATS = ("面", "套餐")


def init() -> None:
    db.conn().executescript(SCHEMA)
    if not db.q1("SELECT 1 FROM ingredients LIMIT 1"):
        for i, (n, u, step, price) in enumerate(INGREDIENTS):
            db.x("INSERT OR IGNORE INTO ingredients(name,unit,step,price,stock,counted_date,sort) VALUES(?,?,?,?,0,NULL,?)",
                 n, u, step, price, i)
    if not db.q1("SELECT 1 FROM recipes LIMIT 1"):
        for m, parts in RECIPES.items():
            for ing, qty in parts.items():
                db.x("INSERT OR IGNORE INTO recipes VALUES(?,?,?)", m, ing, qty)


def purge_demo(_payload=None) -> None:
    db.x("DELETE FROM ledger WHERE demo=1")
    db.x("UPDATE ingredients SET stock=0, counted_date=NULL")


db.on("demo_purged", purge_demo)


# ---------------------------------------------------------------- entries

def add_entries(day: str, entries: list[dict], source: str, raw: str = "") -> list[int]:
    ids = []
    for e in entries:
        kind = e.get("kind")
        if kind not in ("收入", "支出"):
            raise ValueError("类型只能是收入或支出")
        amount = int(round(float(e.get("amount") or 0)))
        if amount <= 0 or amount > 10_000_000:
            raise ValueError(f"「{e.get('item') or '这一笔'}」金额不对")
        item = (e.get("item") or "").strip()
        if not item:
            raise ValueError("每一笔都要有品名")
        datetime.strptime(day, "%Y-%m-%d")
        qty = e.get("qty")
        qty = float(qty) if qty not in (None, "") else None
        up = e.get("unit_price")
        up = int(round(float(up))) if up not in (None, "") else (round(amount / qty) if qty else None)
        ids.append(db.x("""INSERT INTO ledger(date,kind,category,item,qty,unit,unit_price,amount,menu_id,source,raw,created_ts)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        day, kind, e.get("category") or ("其他收入" if kind == "收入" else "杂项"), item, qty,
                        e.get("unit") or "", up, amount, e.get("menu_id"), source, raw, time.time()))
        # a purchase of a tracked ingredient raises its stock
        ing = db.q1("SELECT * FROM ingredients WHERE name=?", item)
        if kind == "支出" and ing and qty and (e.get("unit") or ing["unit"]) == ing["unit"]:
            db.x("UPDATE ingredients SET stock=stock+? WHERE name=?", qty, item)
    db.publish("ledger", {"ids": ids})
    return ids


def delete_entry(eid: int) -> None:
    e = db.q1("SELECT * FROM ledger WHERE id=?", eid)
    if not e:
        raise KeyError(eid)
    ing = db.q1("SELECT * FROM ingredients WHERE name=?", e["item"])
    if e["kind"] == "支出" and ing and e["qty"] and (e["unit"] or ing["unit"]) == ing["unit"]:
        db.x("UPDATE ingredients SET stock=MAX(0,stock-?) WHERE name=?", e["qty"], e["item"])
    db.x("DELETE FROM ledger WHERE id=?", eid)


def scan_sales_today(day: str) -> dict[str, int]:
    """What the scan-to-order system already recorded for that day, per dish (to warn about double counting)."""
    rows = db.q("""SELECT oi.name, SUM(oi.qty) q FROM orders o JOIN order_items oi ON oi.order_id=o.id
                   WHERE date(o.created_ts,'unixepoch','localtime')=? AND o.status!='已取消' GROUP BY oi.name""", day)
    return {r["name"]: r["q"] for r in rows}


# ---------------------------------------------------------------- reports

def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def report(start: str, end: str) -> dict:
    """All money in 分. Income = scan orders (paid amount) + spoken/manual income; expense = ledger expenses."""
    orders = db.q1("""SELECT COUNT(*) n, COALESCE(SUM(pay),0) pay, COALESCE(SUM(total),0) total,
                             COALESCE(SUM(discount),0) disc
                      FROM orders WHERE status!='已取消' AND date(created_ts,'unixepoch','localtime') BETWEEN ? AND ?""",
                       start, end)
    scan_items = db.q("""SELECT oi.name item, SUM(oi.qty) qty, SUM(oi.qty*oi.price) amount
                         FROM orders o JOIN order_items oi ON oi.order_id=o.id
                         WHERE o.status!='已取消' AND date(o.created_ts,'unixepoch','localtime') BETWEEN ? AND ?
                         GROUP BY oi.name ORDER BY amount DESC""", start, end)
    voice_inc = db.q("""SELECT item, category, SUM(COALESCE(qty,0)) qty, SUM(amount) amount, COUNT(*) n FROM ledger
                        WHERE kind='收入' AND date BETWEEN ? AND ? GROUP BY item ORDER BY amount DESC""", start, end)
    exp_cat = db.q("""SELECT category, SUM(amount) amount, COUNT(*) n FROM ledger
                      WHERE kind='支出' AND date BETWEEN ? AND ? GROUP BY category ORDER BY amount DESC""", start, end)
    exp_items = db.q("""SELECT item, category, unit, SUM(COALESCE(qty,0)) qty, SUM(amount) amount FROM ledger
                        WHERE kind='支出' AND date BETWEEN ? AND ? GROUP BY item, unit ORDER BY amount DESC""", start, end)
    entries = db.q("SELECT * FROM ledger WHERE date BETWEEN ? AND ? ORDER BY date, id", start, end)
    inc_scan = orders["pay"]
    inc_voice = sum(r["amount"] for r in voice_inc)
    expense = sum(r["amount"] for r in exp_cat)
    income = inc_scan + inc_voice
    # combined dish ranking: scan + spoken sales of menu items
    dish = defaultdict(lambda: {"qty": 0, "amount": 0})
    for r in scan_items:
        dish[r["item"]]["qty"] += r["qty"]
        dish[r["item"]]["amount"] += r["amount"]
    menu_names = {m["name"] for m in db.menu(include_inactive=True)}
    for r in voice_inc:
        if r["item"] in menu_names:
            dish[r["item"]]["qty"] += r["qty"]
            dish[r["item"]]["amount"] += r["amount"]
    top = sorted(({"item": k, **v} for k, v in dish.items()), key=lambda r: -r["amount"])
    days = []
    d0, d1 = _d(start), _d(end)
    if (d1 - d0).days <= 40:
        per_scan = {r["d"]: r for r in db.q("""SELECT date(created_ts,'unixepoch','localtime') d, COUNT(*) n,
                    SUM(pay) pay FROM orders WHERE status!='已取消' AND date(created_ts,'unixepoch','localtime')
                    BETWEEN ? AND ? GROUP BY d""", start, end)}
        per_l = defaultdict(lambda: {"收入": 0, "支出": 0})
        for r in db.q("SELECT date d, kind, SUM(amount) a FROM ledger WHERE date BETWEEN ? AND ? GROUP BY d, kind",
                      start, end):
            per_l[r["d"]][r["kind"]] = r["a"]
        w = {r["date"]: r["kind"] for r in db.q("SELECT date, kind FROM weather WHERE date BETWEEN ? AND ?", start, end)}
        d = d0
        while d <= d1:
            k = d.isoformat()
            sc = per_scan.get(k, {"n": 0, "pay": 0})
            inc = (sc["pay"] or 0) + per_l[k]["收入"]
            days.append({"date": k, "weekday": "一二三四五六日"[d.weekday()], "weather": w.get(k, ""),
                         "orders": sc["n"], "scan": sc["pay"] or 0, "voice": per_l[k]["收入"], "income": inc,
                         "expense": per_l[k]["支出"], "profit": inc - per_l[k]["支出"]})
            d += timedelta(days=1)
    return {"start": start, "end": end, "orders": orders["n"], "income": income, "income_scan": inc_scan,
            "scan_discount": orders["disc"], "income_voice": inc_voice, "expense": expense, "profit": income - expense,
            "margin": round((income - expense) / income * 100, 1) if income else None,
            "avg_ticket": round(inc_scan / orders["n"]) if orders["n"] else 0,
            "scan_items": scan_items, "voice_income": voice_inc, "expense_by_cat": exp_cat,
            "expense_items": exp_items, "top": top[:10], "days": days, "entries": entries}


def _delta(cur: dict, prev: dict) -> dict:
    out = {}
    for k in ("income", "expense", "profit", "orders"):
        a, b = cur[k], prev[k]
        out[k] = {"prev": b, "diff": a - b, "pct": round((a - b) / b * 100, 1) if b else None}
    return out


def daily(day: str) -> dict:
    d = _d(day)
    cur = report(day, day)
    prev = report((d - timedelta(days=1)).isoformat(), (d - timedelta(days=1)).isoformat())
    lastw = report((d - timedelta(days=7)).isoformat(), (d - timedelta(days=7)).isoformat())
    w = db.q1("SELECT * FROM weather WHERE date=?", day)
    return {"type": "日报", "title": f"{d.month}月{d.day}日（周{'一二三四五六日'[d.weekday()]}）日报", **cur,
            "weather": w, "vs_prev": _delta(cur, prev), "vs_last_week": _delta(cur, lastw),
            "prev_label": "前一天", "lastw_label": "上周同一天"}


def weekly(day: str) -> dict:
    d = _d(day)
    mon = d - timedelta(days=d.weekday())
    sun = mon + timedelta(days=6)
    cur = report(mon.isoformat(), sun.isoformat())
    last = _d(latest_day())
    cut = min(sun, max(last, mon))
    prev = report((mon - timedelta(days=7)).isoformat(), (cut - timedelta(days=7)).isoformat())
    label = "上一周" if cut == sun else f"上周同期（周一至周{'一二三四五六日'[cut.weekday()]}）"
    title = f"{mon.month}月{mon.day}日–{sun.month}月{sun.day}日 周报" + ("" if cut == sun else f"（截至{cut.month}月{cut.day}日）")
    return {"type": "周报", "title": title, **cur, "vs_prev": _delta(cur, prev), "prev_label": label}


def latest_day() -> str:
    """The most recent day that has any data (default report date)."""
    r = db.q1("""SELECT MAX(d) d FROM (SELECT MAX(date(created_ts,'unixepoch','localtime')) d FROM orders
                 UNION ALL SELECT MAX(date) FROM ledger)""")
    return (r and r["d"]) or date.today().isoformat()


def excel(rep: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    y = lambda c: round((c or 0) / 100, 2)  # noqa: E731
    wb = Workbook()
    ws = wb.active
    ws.title = "汇总"
    shop = db.shop()
    head = Font(bold=True)
    fill = PatternFill("solid", fgColor="F4ECE2")
    ws.append([f"{shop['name']} {rep['title']}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"统计区间 {rep['start']} 至 {rep['end']}；金额单位：元；导出时间 {time.strftime('%Y-%m-%d %H:%M')}"])
    ws.append([])
    rows = [("收入合计", y(rep["income"])), ("  其中 扫码点单（自动进账）", y(rep["income_scan"])),
            ("  其中 口述/手记收入", y(rep["income_voice"])), ("支出合计", y(rep["expense"])),
            ("毛利（收入−支出）", y(rep["profit"])), ("扫码订单数", rep["orders"]), ("客单价", y(rep["avg_ticket"]))]
    if rep.get("vs_prev"):
        ws.append(["项目", "本期", rep["prev_label"], "变化"])
        for c in ws[ws.max_row]:
            c.font, c.fill = head, fill
        keymap = {"收入合计": "income", "支出合计": "expense", "毛利（收入−支出）": "profit", "扫码订单数": "orders"}
        for name, v in rows:
            k = keymap.get(name)
            if k:
                p = rep["vs_prev"][k]
                pv = p["prev"] if k == "orders" else y(p["prev"])
                ws.append([name, v, pv, f"{p['pct']:+.1f}%" if p["pct"] is not None else "—"])
            else:
                ws.append([name, v])
    ws.append([])
    ws.append(["支出分类", "金额", "笔数"])
    for c in ws[ws.max_row]:
        c.font, c.fill = head, fill
    for r in rep["expense_by_cat"]:
        ws.append([r["category"], y(r["amount"]), r["n"]])
    ws.column_dimensions["A"].width = 30
    for col in "BCD":
        ws.column_dimensions[col].width = 14

    def sheet(title, header, data):
        s = wb.create_sheet(title)
        s.append(header)
        for c in s[1]:
            c.font, c.fill = head, fill
        for r in data:
            s.append(r)
        for i, _ in enumerate(header):
            s.column_dimensions[chr(65 + i)].width = 16 if i else 20
        return s

    sheet("菜品销量", ["菜品", "数量", "金额（元）"], [[r["item"], r["qty"], y(r["amount"])] for r in rep["top"]])
    if rep["days"] and len(rep["days"]) > 1:
        sheet("按天", ["日期", "星期", "天气", "扫码订单", "扫码收入", "口述收入", "支出", "毛利"],
              [[d["date"], d["weekday"], d["weather"], d["orders"], y(d["scan"]), y(d["voice"]), y(d["expense"]),
                y(d["profit"])] for d in rep["days"]])
    sheet("账目明细", ["日期", "类型", "分类", "品名", "数量", "单位", "单价（元）", "金额（元）", "来源", "原话"],
          [[e["date"], e["kind"], e["category"], e["item"], e["qty"], e["unit"],
            y(e["unit_price"]) if e["unit_price"] else None, y(e["amount"]), e["source"], e["raw"]]
           for e in rep["entries"]])
    for s in wb.worksheets:
        for row in s.iter_rows():
            for c in row:
                c.alignment = Alignment(vertical="center")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- weather

WMO = {0: "晴", 1: "晴", 2: "多云", 3: "阴", 45: "阴", 48: "阴"}


def _wmo_kind(code: int, precip: float) -> str:
    if code in WMO:
        return WMO[code]
    if code in (71, 73, 75, 77, 85, 86):
        return "雪"
    if precip >= 10 or code in (65, 82, 95, 96, 99):
        return "大雨"
    return "小雨"


def fetch_forecast(timeout: float = 4.0) -> dict:
    """Open-Meteo free forecast (no key). Stores the next days in the weather table; returns {date: kind}."""
    s = db.shop()
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={s['lat']}&longitude={s['lon']}"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum"
           "&timezone=Asia%2FShanghai&forecast_days=3")
    with urllib.request.urlopen(url, timeout=timeout) as r:
        d = json.loads(r.read().decode())["daily"]
    out = {}
    for i, day in enumerate(d["time"]):
        p = d["precipitation_sum"][i] or 0
        kind = _wmo_kind(int(d["weather_code"][i] or 0), p)
        db.x("INSERT OR REPLACE INTO weather VALUES(?,?,?,?,?,?)", day, kind, d["temperature_2m_max"][i],
             d["temperature_2m_min"][i], p, "Open-Meteo 预报")
        out[day] = kind
    return out


def weather_for(day: str, manual: str | None = None) -> dict:
    if manual:
        db.x("INSERT OR REPLACE INTO weather(date,kind,tmax,tmin,precip,source) VALUES(?,?,NULL,NULL,NULL,'店主手选')",
             day, manual)
        return {"kind": manual, "source": "店主手选"}
    w = db.q1("SELECT * FROM weather WHERE date=?", day)
    if w and w["source"] != "模拟" and w["source"] != "Open-Meteo 预报":
        return {"kind": w["kind"], "source": w["source"]}
    try:
        fc = fetch_forecast()
        if day in fc:
            return {"kind": fc[day], "source": "Open-Meteo 天气预报"}
    except Exception as e:  # offline / blocked
        print("  [#18] 天气预报取不到：", str(e)[:120])
        if w:
            return {"kind": w["kind"], "source": w["source"]}
        return {"kind": None, "source": "天气预报暂时取不到（这台电脑没联网或预报网站不通），请手选天气"}
    return {"kind": w["kind"] if w else None, "source": (w or {}).get("source", "无")}


# ---------------------------------------------------------------- forecasting & prep

def _sales_by_day() -> dict[str, dict[str, float]]:
    """{date: {dish: qty}} from scan orders + spoken sales of menu dishes."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in db.q("""SELECT date(o.created_ts,'unixepoch','localtime') d, oi.name, SUM(oi.qty) q
                     FROM orders o JOIN order_items oi ON oi.order_id=o.id WHERE o.status!='已取消'
                     GROUP BY d, oi.name"""):
        out[r["d"]][r["name"]] += r["q"]
    menu_names = {m["name"] for m in db.menu(include_inactive=True)}
    for r in db.q("SELECT date d, item, SUM(qty) q FROM ledger WHERE kind='收入' AND qty IS NOT NULL GROUP BY d, item"):
        if r["item"] in menu_names:
            out[r["d"]][r["item"]] += r["q"]
    return out


def weather_factors(sales: dict | None = None) -> dict:
    """Learn from this shop's own history how rain changes the number of bowls (main dishes)."""
    sales = sales if sales is not None else _sales_by_day()
    cats = {m["name"]: m["category"] for m in db.menu(include_inactive=True)}
    w = {r["date"]: r["kind"] for r in db.q("SELECT date, kind FROM weather")}
    totals = {d: sum(q for n, q in items.items() if cats.get(n) in MAIN_CATS) for d, items in sales.items()}
    totals = {d: t for d, t in totals.items() if t > 0}
    by_type = defaultdict(list)
    for d, t in totals.items():
        by_type[_d(d).weekday() >= 5].append(t)
    mean_type = {k: sum(v) / len(v) for k, v in by_type.items()}
    ratios = defaultdict(list)
    for d, t in totals.items():
        if d in w:
            ratios[WEATHER_CLASS.get(w[d], "不下雨")].append(t / mean_type[_d(d).weekday() >= 5])
    raw = {k: (sum(v) / len(v), len(v)) for k, v in ratios.items()}
    dry = raw.get("不下雨", (1.0, 0))[0] or 1.0
    out = {}
    for k in ("不下雨", "小雨", "大雨"):
        if k in raw:
            r, n = raw[k]
            f = 1 + (r / dry - 1) * n / (n + 2)  # shrink toward 1 when there are few such days
            out[k] = {"factor": round(max(0.5, min(1.3, f)), 3), "days": n}
        else:
            out[k] = {"factor": 1.0, "days": 0}
    return out


def forecast(target: str, weather_kind: str | None) -> dict:
    t = _d(target)
    sales = _sales_by_day()
    factors = weather_factors(sales)
    wcls = WEATHER_CLASS.get(weather_kind or "", "不下雨")
    wf = factors[wcls]["factor"] if weather_kind else 1.0
    wmap = {r["date"]: r["kind"] for r in db.q("SELECT date, kind FROM weather")}
    hist_days = sorted(d for d in sales if d < target and sum(sales[d].values()) > 0)
    recent = hist_days[-7:]
    same_wd = [d for d in hist_days if _d(d).weekday() == t.weekday()][-4:]

    def norm(d, item):
        f = factors[WEATHER_CLASS.get(wmap.get(d, ""), "不下雨")]["factor"]
        return sales[d].get(item, 0) / (f or 1)

    items = []
    for m in db.menu():
        name = m["name"]
        r7 = sum(norm(d, name) for d in recent) / len(recent) if recent else 0
        sw = sum(norm(d, name) for d in same_wd) / len(same_wd) if same_wd else None
        if sw is not None and len(same_wd) >= 2:
            base = 0.6 * sw + 0.4 * r7
            why = f"过去 {len(same_wd)} 个周{'一二三四五六日'[t.weekday()]}平均 {sw:.1f}{m['unit']}，最近 {len(recent)} 天日均 {r7:.1f}{m['unit']}（都已按当天天气折算），按 6:4 合成基准 {base:.1f}"
        else:
            base = r7
            why = f"同星期的记录不足 2 天，用最近 {len(recent)} 天日均 {r7:.1f}{m['unit']}作基准"
        est = base * wf
        if weather_kind:
            why += f"；明天{weather_kind}，本店{wcls}天的销量约为不下雨时的 {factors[wcls]['factor'] * 100:.0f}%（依据 {factors[wcls]['days']} 天记录），×{wf:.2f}"
        why += f" → 预计 {math.ceil(est - 1e-9)}{m['unit']}"
        if m["sold_out"]:
            why += "（目前标记售罄，明天如恢复供应请按此准备）"
        items.append({"name": name, "unit": m["unit"], "same_weekday": round(sw, 1) if sw is not None else None,
                      "recent7": round(r7, 1), "base": round(base, 1), "weather_factor": wf,
                      "forecast": math.ceil(est - 1e-9) if est > 0.05 else 0, "reason": why})
    return {"target": target, "weather": weather_kind, "weather_class": wcls, "factors": factors,
            "history_days": len(hist_days), "recent_days": recent, "same_weekday_days": same_wd, "items": items}


def _expand(name: str, qty: float, rec: dict, out: dict, via: str, depth: int = 0) -> None:
    for ing, per in rec.get(name, {}).items():
        if ing.startswith("@") and depth < 3:
            _expand(ing[1:], qty * per, rec, out, via, depth + 1)
        elif not ing.startswith("@"):
            out[ing]["need"] += qty * per
            out[ing]["from"][via] += qty * per


def stock_estimate() -> dict[str, dict]:
    """Counted stock + purchases since the count − what the dishes sold since the count used up."""
    rec = recipes()
    ings = {r["name"]: r for r in db.q("SELECT * FROM ingredients ORDER BY sort")}
    out = {}
    sales = _sales_by_day()
    today = date.today().isoformat()
    for name, r in ings.items():
        out[name] = {"counted": r["stock"], "counted_date": r["counted_date"], "used": 0.0, "bought": 0.0}
    for name, r in ings.items():
        if not r["counted_date"]:
            continue
        for d, items in sales.items():
            if r["counted_date"] < d <= today:
                use = defaultdict(lambda: {"need": 0.0, "from": defaultdict(float)})
                for dish, q in items.items():
                    _expand(dish, q, rec, use, dish)
                out[name]["used"] += use[name]["need"] if name in use else 0
        b = db.q1("SELECT COALESCE(SUM(qty),0) q FROM ledger WHERE kind='支出' AND item=? AND unit=? AND date>?",
                  name, r["unit"], r["counted_date"])
        out[name]["bought"] = b["q"]
    for name, v in out.items():
        # stock column already includes purchases added after the count (add_entries raises it)
        v["estimate"] = max(0.0, round(v["counted"] - v["used"], 2))
    return out


def recipes() -> dict[str, dict[str, float]]:
    rec: dict[str, dict[str, float]] = defaultdict(dict)
    for r in db.q("SELECT * FROM recipes"):
        rec[r["menu_name"]][r["ingredient"]] = r["qty"]
    return rec


def prep(target: str, weather_kind: str | None, margin: float = 0.1) -> dict:
    fc = forecast(target, weather_kind)
    rec = recipes()
    need: dict = defaultdict(lambda: {"need": 0.0, "from": defaultdict(float)})
    for it in fc["items"]:
        if it["forecast"]:
            _expand(it["name"], it["forecast"], rec, need, it["name"])
    stock = stock_estimate()
    lines = []
    for ing in db.q("SELECT * FROM ingredients ORDER BY sort"):
        name, unit, step = ing["name"], ing["unit"], ing["step"] or 1
        n = need[name]["need"] if name in need else 0.0
        if n <= 0:
            continue
        with_margin = n * (1 + margin)
        st = stock.get(name, {}).get("estimate", 0.0)
        gap = with_margin - st
        buy = math.ceil(gap / step - 1e-9) * step if gap > 0 else 0
        top = sorted(need[name]["from"].items(), key=lambda kv: -kv[1])[:3]
        src = "、".join(f"{k} {v:.1f}{unit}" for k, v in top)
        stock_txt = f"估算库存 {st:g}{unit}" + (f"（{stock[name]['counted_date']} 盘点 {stock[name]['counted']:g}{unit}，此后用掉约 {stock[name]['used']:.1f}{unit}）" if stock.get(name, {}).get("counted_date") else "（还没盘点过，按 0 算）")
        if buy > 0:
            why = f"明天预计用 {n:.1f}{unit}（{src}），加 {margin * 100:.0f}% 余量 = {with_margin:.1f}{unit}；{stock_txt}；差 {gap:.1f}{unit}，按每 {step:g}{unit} 一份取整 → 进 {buy:g}{unit}"
        else:
            why = f"明天预计用 {n:.1f}{unit}，加余量 {with_margin:.1f}{unit}；{stock_txt}，够用，不用进"
        lines.append({"name": name, "unit": unit, "need": round(n, 2), "with_margin": round(with_margin, 2),
                      "stock": st, "buy": round(buy, 2), "cost": round(buy * (ing["price"] or 0)),
                      "reason": why})
    return {**fc, "margin": margin, "ingredients": lines,
            "total_cost": sum(l["cost"] for l in lines)}


# ---------------------------------------------------------------- demo history (30 days of purchases)

def seed_demo() -> dict:
    """Shared 30-day simulated orders (shop.demo) + matching simulated purchases/expenses (demo=1)."""
    init()
    info = demo.seed()
    if db.q1("SELECT 1 FROM ledger WHERE demo=1 LIMIT 1"):
        return info
    rng = random.Random(18)
    meta = db.get("demo_seeded") or {}
    if not meta:
        return info
    start, end = _d(meta["start"]), _d(meta["end"])
    rec = recipes()
    ings = {r["name"]: r for r in db.q("SELECT * FROM ingredients")}
    sales = _sales_by_day()
    use_by_day = {}
    d = start
    while d <= end:
        use = defaultdict(lambda: {"need": 0.0, "from": defaultdict(float)})
        for dish, q in sales.get(d.isoformat(), {}).items():
            _expand(dish, q, rec, use, dish)
        use_by_day[d] = {k: v["need"] for k, v in use.items()}
        d += timedelta(days=1)
    every = {"面条": 1, "黄瓜": 1, "豆芽": 1, "猪肉末": 1, "鱼籽": 2, "牛肉": 2, "鸡蛋": 3, "豆干": 4, "香菇": 5,
             "海带丝": 3, "黄酱": 5, "酸梅汤料": 6, "绿豆": 7, "豆奶": 7}
    stock = {k: 0.0 for k in ings}
    rows = []

    def add(day, kind, cat, item, qty, unit, amount, raw):
        rows.append((day.isoformat(), kind, cat, item, qty, unit, round(amount / qty) if qty else None, amount,
                     None, "模拟", raw, time.time(), 1))

    d = start
    i = 0
    while d <= end:
        for name, period in every.items():
            if i % period:
                continue
            ing = ings[name]
            horizon = sum(use_by_day.get(d + timedelta(days=k), {}).get(name, 0) for k in range(period))
            gap = horizon * 1.08 - stock[name]
            if gap <= 0:
                continue
            q = math.ceil(gap / ing["step"]) * ing["step"]
            price = round(ing["price"] * rng.uniform(0.95, 1.06))
            amt = round(q * price / 10) * 10
            stock[name] += q
            add(d, "支出", "食材", name, q, ing["unit"], amt, f"进了{name}{q:g}{ing['unit']}一共{amt / 100:g}块")
        for name in stock:
            stock[name] = max(0.0, stock[name] - use_by_day[d].get(name, 0))
        if d.day == 1:
            add(d, "支出", "房租", "房租", None, "", 900000, "交了房租九千")
        if d.day == 10:
            add(d, "支出", "人工", "工资", None, "", 900000, "发了两个人的工资九千")
        if d.weekday() == 0:
            a = rng.randint(38, 46) * 1000
            add(d, "支出", "水电燃气", "燃气费", None, "", a, f"燃气费{a / 100:g}")
        if d.day == 5:
            add(d, "支出", "水电燃气", "电费", None, "", 86000, "交了电费八百六")
            add(d, "支出", "水电燃气", "水费", None, "", 16000, "水费一百六")
        if i % 4 == 0:
            add(d, "支出", "包材", "打包盒", 3, "箱", 12000, "打包盒三箱一百二")
        if i % 6 == 2:
            a = rng.randint(30, 80) * 100
            add(d, "支出", "杂项", rng.choice(["洗洁精", "纸巾", "垃圾袋"]), None, "", a, "")
        d += timedelta(days=1)
        i += 1
    with db.LOCK:
        c = db.conn()
        c.executemany("""INSERT INTO ledger(date,kind,category,item,qty,unit,unit_price,amount,menu_id,source,raw,
                         created_ts,demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        for name, v in stock.items():
            c.execute("UPDATE ingredients SET stock=?, counted_date=? WHERE name=?", (round(v, 2), end.isoformat(), name))
        c.commit()
    return {**info, "ledger_rows": len(rows)}


from shop import demo  # noqa: E402  (after db hooks)
