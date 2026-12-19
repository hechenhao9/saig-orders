"""#17 点单页的「问一问」：按菜单数据回答价格、辣度、荤素、过敏原，按人数和预算推荐。

规则版不需要联网，也不会编造菜单里没有的东西：所有回答都从当前菜单（含售罄状态）里取。
配置了 SHOP_LLM_* 时，只让模型把规则算出的结果说得更口语，推荐的菜仍以规则为准。
"""
from __future__ import annotations

import json
import os
import re

CN_NUM = {"一": 1, "两": 2, "二": 2, "俩": 2, "三": 3, "仨": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
ALLERGEN_WORDS = {"鱼": ["鱼", "海鲜", "鱼籽", "鱼子"], "蛋": ["蛋", "鸡蛋"], "小麦": ["麸质", "小麦", "面粉"],
                  "大豆": ["大豆", "黄豆", "豆制品"]}


def _yuan(c: int) -> str:
    return f"{c / 100:.2f}".rstrip("0").rstrip(".")


def _num(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    if s in CN_NUM:
        return CN_NUM[s]
    if len(s) == 2 and s[0] == "十" and s[1] in CN_NUM:
        return 10 + CN_NUM[s[1]]
    if len(s) >= 2 and s[-1] == "十" and s[0] in CN_NUM:
        return CN_NUM[s[0]] * 10
    if len(s) == 3 and s[1] == "十":
        return CN_NUM.get(s[0], 0) * 10 + CN_NUM.get(s[2], 0)
    return None


def find_items(text: str, menu: list[dict]) -> list[dict]:
    """Menu items named in the text (longest names first, aliases included)."""
    names = []
    for m in menu:
        for n in [m["name"]] + [a for a in (m.get("aliases") or "").split(",") if a]:
            names.append((n, m))
    names.sort(key=lambda p: -len(p[0]))
    found, used = [], text
    for n, m in names:
        if n and n in used and m not in found:
            found.append(m)
            used = used.replace(n, "")
    return found


def parse_prefs(text: str) -> dict:
    p = {"people": None, "budget": None, "no_spicy": False, "spicy": False, "veg": False, "avoid": set(),
         "kid": False, "drink": False, "light": False}
    m = re.search(r"([0-9一两二俩三仨四五六七八九十]+)\s*(个人|位|人|口人)", text)
    if m:
        p["people"] = _num(m.group(1))
    if re.search(r"(我一个|一个人|自己吃|就我)", text):
        p["people"] = 1
    m = re.search(r"([0-9一两二三四五六七八九十]+)\s*(块|元|块钱)", text)
    if m and re.search(r"(以内|以下|左右|预算|不超过|之内|只有|内)", text):
        v = _num(m.group(1))
        if v:
            p["budget"] = v * 100
    if re.search(r"(不吃辣|不要辣|不能吃辣|免辣|不辣的|清淡|怕辣)", text):
        p["no_spicy"] = True
    elif re.search(r"(辣的|吃辣|重口|来点辣)", text):
        p["spicy"] = True
    if re.search(r"(素|吃斋|不吃肉|素食)", text):
        p["veg"] = True
    for a, words in ALLERGEN_WORDS.items():
        if any(re.search(rf"(不吃|过敏|不能吃|忌){w}", text) or re.search(rf"{w}过敏", text) for w in words):
            p["avoid"].add(a)
    if re.search(r"(小孩|孩子|儿童|宝宝|小朋友)", text):
        p["kid"] = True
    if re.search(r"(喝|饮料|汤)", text):
        p["drink"] = True
    return p


def _ok(m: dict, p: dict) -> bool:
    if m["sold_out"] or not m["active"]:
        return False
    if p["no_spicy"] and m["spicy"] > 1:
        return False
    if p["veg"] and not m["veg"]:
        return False
    al = set(a for a in (m.get("allergens") or "").split(",") if a)
    if al & p["avoid"]:
        return False
    return True


def recommend(p: dict, menu: list[dict]) -> tuple[list[dict], list[str]]:
    """Return [{id,name,price,qty}] and reasons. Deterministic, menu-only."""
    people = max(1, min(p["people"] or 1, 12))
    by_cat: dict[str, list[dict]] = {}
    for m in menu:
        if _ok(m, p):
            by_cat.setdefault(m["category"], []).append(m)
    mains = sorted(by_cat.get("面", []), key=lambda m: (-m["signature"], m["sort"]))
    sets = sorted(by_cat.get("套餐", []), key=lambda m: m["sort"])
    sides = sorted(by_cat.get("小菜", []), key=lambda m: m["sort"])
    drinks = sorted(by_cat.get("饮品", []), key=lambda m: m["sort"])
    pick: dict[int, dict] = {}
    reasons = []

    def add(m, q=1):
        if m["id"] in pick:
            pick[m["id"]]["qty"] += q
        else:
            pick[m["id"]] = {"id": m["id"], "name": m["name"], "price": m["price"], "qty": q}

    budget = p["budget"]
    single = next((s for s in sets if "单人" in s["name"]), None)
    double = next((s for s in sets if "双人" in s["name"]), None)
    if people == 2 and double and (budget is None or double["price"] <= budget):
        add(double)
        reasons.append("两个人点双人套餐，比单点省一点")
    elif people == 1 and single and not p["kid"] and (budget is None or single["price"] <= budget) and not p["veg"]:
        add(single)
        reasons.append("一个人点单人套餐，面、卤蛋、饮品都有")
    else:
        if not mains:
            return [], ["按您的要求，现在没有合适的面（可能售罄了），可以问问店员"]
        plain = [m for m in mains if "儿童" not in m["name"] and "双份" not in m["name"]] or mains
        first = plain[0]
        second = next((m for m in plain if not m["signature"]), plain[min(1, len(plain) - 1)])
        for i in range(people):
            if p["kid"] and i == people - 1:
                kid = next((m for m in mains if "儿童" in m["name"]), None)
                if kid:
                    add(kid)
                    continue
            add(first if i % 2 == 0 else second)
        if people >= 2 and sides:
            add(sides[0])
        if (p["drink"] or people == 1) and drinks:
            add(drinks[0])
    total = sum(v["price"] * v["qty"] for v in pick.values())
    # trim to budget: drop the cheapest extras first, then downgrade mains
    if budget is not None:
        for m in sorted(pick.values(), key=lambda v: v["price"]):
            if total <= budget:
                break
            cat = next((x["category"] for x in menu if x["id"] == m["id"]), "")
            if cat in ("小菜", "饮品", "加料"):
                total -= m["price"] * m["qty"]
                m["qty"] = 0
        pick = {k: v for k, v in pick.items() if v["qty"] > 0}
        if total > budget:
            cheap = sorted([m for m in mains if "儿童" not in m["name"]] or mains, key=lambda m: m["price"])
            if cheap:
                pick = {}
                add(cheap[0], people)
                total = cheap[0]["price"] * people
        if total > budget:
            reasons.append(f"预算 {_yuan(budget)} 元有点紧，最便宜的组合要 {_yuan(total)} 元")
        else:
            reasons.append(f"合计 {_yuan(total)} 元，在预算 {_yuan(budget)} 元以内")
    if not reasons or (len(reasons) == 1 and "预算" in reasons[0]):
        mains_n = sum(v["qty"] for v in pick.values() if any(x["id"] == v["id"] and x["category"] == "面" for x in menu))
        extra = [v["name"] for v in pick.values() if any(x["id"] == v["id"] and x["category"] in ("小菜",) for x in menu)]
        drink = [v["name"] for v in pick.values() if any(x["id"] == v["id"] and x["category"] == "饮品" for x in menu)]
        r0 = f"{people} 个人 {mains_n} 碗面" if people > 1 else ("一碗面配" + "、".join(drink) if drink else "一碗面")
        if extra:
            r0 += f"，加{'、'.join(extra)}一起吃"
        reasons.insert(0, r0)
    if p["no_spicy"]:
        reasons.append("都不辣")
    if p["veg"]:
        reasons.append("都是素的")
    if p["avoid"]:
        reasons.append("避开了" + "、".join(sorted(p["avoid"])))
    return list(pick.values()), reasons


def answer(text: str, menu: list[dict], shop: dict) -> dict:
    text = (text or "").strip()[:200]
    if not text:
        return {"text": "您可以问：几个人吃点什么、多少钱、辣不辣、有没有素的、有没有鱼。", "suggest": []}
    items = find_items(text, menu)
    p = parse_prefs(text)
    sold = [m for m in items if m["sold_out"]]

    if re.search(r"(几点|营业|开门|关门)", text):
        return {"text": f"营业时间：{shop.get('hours', '')}。", "suggest": []}
    if re.search(r"(在哪|地址|怎么走)", text):
        return {"text": f"地址：{shop.get('address', '')}。", "suggest": []}
    if items and re.search(r"(辣|麻)", text) and not re.search(r"(不吃辣|不要辣|怕辣)", text):
        parts = [f"{m['name']}{['不辣', '微辣（可以跟店员说免辣）', '比较辣'][min(m['spicy'], 2)]}" for m in items]
        return {"text": "；".join(parts) + "。", "suggest": [_s(m) for m in items if not m["sold_out"]]}
    if items and re.search(r"(过敏|有没有|含不含|含有|里面有)", text) and any(
            w in text for ws in ALLERGEN_WORDS.values() for w in ws):
        parts = []
        for m in items:
            al = [a for a in (m.get("allergens") or "").split(",") if a]
            parts.append(f"{m['name']}含：{'、'.join(al) if al else '没有标注常见过敏原'}")
        return {"text": "；".join(parts) + "。过敏严重的请再跟店员确认。", "suggest": []}
    if items and not re.search(r"(推荐|吃什么|点什么|怎么点|几个人|预算)", text):
        parts = []
        for m in items:
            s = f"{m['name']} {_yuan(m['price'])} 元/{m['unit']}"
            if m["sold_out"]:
                s += "（今天卖完了）"
            elif m.get("descr"):
                s += f"，{m['descr']}"
            parts.append(s)
        return {"text": "；".join(parts) + "。", "suggest": [_s(m) for m in items if not m["sold_out"]]}
    if re.search(r"(素|吃斋|不吃肉)", text) and not re.search(r"(推荐|几个人|个人|吃什么|点什么)", text):
        veg = [m for m in menu if m["veg"] and not m["sold_out"]]
        return {"text": "素的有：" + "、".join(f"{m['name']} {_yuan(m['price'])} 元" for m in veg) + "。",
                "suggest": [_s(m) for m in veg if m["category"] in ("面", "小菜")][:4]}
    if re.search(r"(不辣|不吃辣|怕辣)", text) and not re.search(r"(推荐|几个人|个人|吃什么|点什么)", text):
        mild = [m for m in menu if m["spicy"] == 0 and not m["sold_out"] and m["category"] in ("面", "套餐", "小菜")]
        return {"text": "不辣的有：" + "、".join(m["name"] for m in mild) + "。",
                "suggest": [_s(m) for m in mild][:4]}
    if re.search(r"(便宜|实惠|最低|多少钱|价格|价钱|菜单|有什么|有啥)", text) and not re.search(r"(推荐|几个人|个人|预算)", text):
        cats: dict[str, list] = {}
        for m in menu:
            if not m["sold_out"]:
                cats.setdefault(m["category"], []).append(f"{m['name']}{_yuan(m['price'])}")
        return {"text": "；".join(f"{c}：{'、'.join(v)}" for c, v in cats.items()) + "（单位：元）。", "suggest": []}

    pick, reasons = recommend(p, menu)
    if not pick:
        return {"text": "；".join(reasons), "suggest": []}
    total = sum(s["price"] * s["qty"] for s in pick)
    txt = "推荐：" + "、".join(f"{s['name']}×{s['qty']}" for s in pick) + f"，共 {_yuan(total)} 元。" + "；".join(reasons) + "。"
    if sold:
        txt = "、".join(m["name"] for m in sold) + "今天卖完了。" + txt
    return {"text": txt, "suggest": pick, "total": total}


def _s(m: dict) -> dict:
    return {"id": m["id"], "name": m["name"], "price": m["price"], "qty": 1}


BANNED = re.compile(r"(最正宗|最好吃|第一|顶级|唯一|治|疗效|保健|延年|养生功效)")


def llm_answer(question: str, menu: list[dict], shop: dict, history: list[dict] | None = None) -> dict | None:
    """大模型点单助手：听懂顾客的话，按当前菜单推荐。

    模型只决定"推荐哪几样、各几份、怎么说"；菜名必须能对上菜单、售罄的剔除、价格和合计由服务端按菜单重算，
    回复里出现的金额若与菜单不符、或出现极限词/功效说法，整条作废并退回规则答案。
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
    from saig import llm  # noqa: PLC0415

    if not llm.enabled() or not question.strip():
        return None
    slim = [{"name": m["name"], "price_yuan": m["price"] / 100, "unit": m["unit"], "category": m["category"],
             "spicy": m["spicy"], "veg": bool(m["veg"]), "allergens": m.get("allergens") or "",
             "descr": m.get("descr") or "", "sold_out": bool(m["sold_out"])} for m in menu]
    sysmsg = (f"你是「{shop.get('name', '本店')}」的扫码点单助手，像店里热情的服务员一样说话，简短口语。"
              f"营业时间：{shop.get('hours', '')}；地址：{shop.get('address', '')}。\n"
              "只能用下面菜单 JSON 里的菜和价格；sold_out=true 的菜今天没有，不能推荐；spicy 0=不辣 1=微辣 2=中辣 3=特辣。"
              "顾客说了人数就按人数配份量（一般每人一碗面，可加小菜饮品），说了预算合计不能超。"
              "有过敏或忌口要避开 allergens 里的成分。菜单里没有的东西直接说没有，不要编。"
              "不准用“最”“第一”“正宗”等极限词，不准说任何功效。\n"
              "只输出 JSON：{\"reply\": \"给顾客的话，60字以内\", \"suggest\": [{\"name\": \"菜名\", \"qty\": 份数}]}，"
              "不需要推荐时 suggest 为空数组。\n菜单：" + json.dumps(slim, ensure_ascii=False))
    msgs = [{"role": "system", "content": sysmsg}]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
            msgs.append({"role": h["role"], "content": h["content"][:300]})
    msgs.append({"role": "user", "content": question[:300]})
    data = llm.chat_json(msgs, temperature=0.4, max_tokens=400, order="17", purpose="点单问答")
    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        return None
    reply = data["reply"].strip()
    if not reply or BANNED.search(reply):
        return None
    by_name = {}
    for m in menu:
        for n in [m["name"]] + [a for a in (m.get("aliases") or "").split(",") if a]:
            by_name[n] = m
    pick = []
    for sg in data.get("suggest") or []:
        if not isinstance(sg, dict):
            continue
        m = by_name.get(str(sg.get("name", "")).strip())
        if not m or m["sold_out"]:
            continue
        try:
            q = max(1, min(int(sg.get("qty") or 1), 20))
        except (TypeError, ValueError):
            q = 1
        pick.append({"id": m["id"], "name": m["name"], "price": m["price"], "qty": q})
    total = sum(x["price"] * x["qty"] for x in pick)
    allowed = {round(m["price"] / 100, 2) for m in menu} | {round(total / 100, 2)}
    allowed |= {round(x["price"] * x["qty"] / 100, 2) for x in pick}
    for v in re.findall(r"(\d+(?:\.\d+)?)\s*(?:元|块)", reply):
        if round(float(v), 2) not in allowed:
            if pick:  # 模型算错钱：保留推荐，金额改成服务端算的
                reply = re.sub(r"(合计|一共|共|总共)?\s*\d+(?:\.\d+)?\s*(?:元|块)[钱]?", "", reply).rstrip("，,。 ")
                reply += f"。合计 {_yuan(total)} 元。"
                break
            return None
    out = {"text": reply, "suggest": pick, "by": "llm", "model": llm.status()["model"]}
    if pick:
        out["total"] = total
    return out
