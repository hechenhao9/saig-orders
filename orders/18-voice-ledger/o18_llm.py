"""可选：本地规则没把握时，用店主自己配置的大模型（OpenAI 兼容接口）再解析一次。

不配置就完全不用；配置了也只发送这一句记账原话和菜单名称价格，不发送任何历史账目。
配置：仓库根目录 llm.env（common/saig/llm.py，默认比赛方接口 https://llm.markyin.com/v1）。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import date


def _llm():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
    from saig import llm  # noqa: PLC0415
    return llm


def enabled() -> bool:
    return _llm().enabled()


PROMPT = """你是小面馆的记账助手。把店主的一句话拆成账目，只输出 JSON：
{"date":"YYYY-MM-DD","entries":[{"kind":"收入|支出","item":"品名","category":"菜品销售|其他收入|食材|包材|房租|水电燃气|人工|平台费|杂项","qty":数字或null,"unit":"","unit_price":分或null,"amount":分}]}
金额一律用"分"（18 元 = 1800）。卖菜单上的菜是收入，品名用菜单原名；没说单价就用菜单价。今天是 %s。
菜单：%s"""


def parse(text: str, menu: list[dict], today: date) -> dict | None:
    llm = _llm()
    data = llm.chat_json([{"role": "system", "content": PROMPT % (today.isoformat(), "；".join(
        f"{m['name']} {m['price'] / 100:g}元/{m['unit']}" for m in menu))},
        {"role": "user", "content": text}], temperature=0, max_tokens=600, order="18", purpose="语音记账解析")
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return None
    names = {x["name"]: x for x in menu}
    for e in data.get("entries", []):
        row = names.get(e.get("item"))
        e.update({"menu_id": row["id"] if row else None, "menu_price": row["price"] if row else None,
                  "raw": text, "flags": [f"大模型（{llm.status()['model']}）解析，请核对"]})
    data.setdefault("date", today.isoformat())
    data["text"] = text
    return data
