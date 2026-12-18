"""可选：本地规则没把握时，用店主自己配置的大模型（OpenAI 兼容接口）再解析一次。

不配置就完全不用；配置了也只发送这一句记账原话和菜单名称价格，不发送任何历史账目。
环境变量：SHOP_LLM_BASE_URL、SHOP_LLM_API_KEY、SHOP_LLM_MODEL
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import date


def enabled() -> bool:
    return bool(os.environ.get("SHOP_LLM_BASE_URL") and os.environ.get("SHOP_LLM_API_KEY"))


PROMPT = """你是小面馆的记账助手。把店主的一句话拆成账目，只输出 JSON：
{"date":"YYYY-MM-DD","entries":[{"kind":"收入|支出","item":"品名","category":"菜品销售|其他收入|食材|包材|房租|水电燃气|人工|平台费|杂项","qty":数字或null,"unit":"","unit_price":分或null,"amount":分}]}
金额一律用"分"（18 元 = 1800）。卖菜单上的菜是收入，品名用菜单原名；没说单价就用菜单价。今天是 %s。
菜单：%s"""


def parse(text: str, menu: list[dict], today: date) -> dict | None:
    base = os.environ["SHOP_LLM_BASE_URL"].rstrip("/")
    body = {"model": os.environ.get("SHOP_LLM_MODEL", "deepseek-chat"), "temperature": 0,
            "messages": [{"role": "system", "content": PROMPT % (today.isoformat(), "；".join(
                f"{m['name']} {m['price'] / 100:g}元/{m['unit']}" for m in menu))},
                {"role": "user", "content": text}]}
    req = urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json",
                                  "Authorization": "Bearer " + os.environ["SHOP_LLM_API_KEY"]})
    with urllib.request.urlopen(req, timeout=15) as r:
        content = json.loads(r.read())["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", content, re.S)
    data = json.loads(m.group()) if m else None
    if not data:
        return None
    names = {x["name"]: x for x in menu}
    for e in data.get("entries", []):
        row = names.get(e.get("item"))
        e.update({"menu_id": row["id"] if row else None, "menu_price": row["price"] if row else None,
                  "raw": text, "flags": ["大模型解析，请核对"]})
    data.setdefault("date", today.isoformat())
    data["text"] = text
    return data
