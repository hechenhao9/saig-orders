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


def llm_polish(question: str, result: dict, menu: list[dict]) -> str | None:
    """Optional: let a configured model rephrase the rule answer. Falls back silently."""
    base, key = os.environ.get("SHOP_LLM_BASE_URL"), os.environ.get("SHOP_LLM_API_KEY")
    if not base or not key:
        return None
    try:
        import httpx

        slim = [{k: m[k] for k in ("name", "price", "category", "spicy", "veg", "allergens", "sold_out")} for m in menu]
        msg = [{"role": "system", "content": "你是面馆点单助手。只能使用给出的菜单 JSON 和规则答案里的信息，价格单位是分，"
                                              "回答时换算成元。不准编造菜单外的菜、价格或功效，不用“最”“第一”等字眼。60 字以内。"},
               {"role": "user", "content": f"菜单：{json.dumps(slim, ensure_ascii=False)}\n顾客问：{question}\n"
                                           f"规则答案：{result['text']}\n请把规则答案说得自然一点，内容不能变。"}]
        r = httpx.post(base.rstrip("/") + "/chat/completions", headers={"Authorization": f"Bearer {key}"},
                       json={"model": os.environ.get("SHOP_LLM_MODEL", "deepseek-chat"), "messages": msg,
                             "temperature": 0.3, "max_tokens": 160}, timeout=8)
        out = r.json()["choices"][0]["message"]["content"].strip()
        if re.search(r"(最|第一|正宗|顶级|唯一)", out):
            return None
        return out
    except Exception:
        return None
