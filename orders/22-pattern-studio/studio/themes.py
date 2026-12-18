"""Theme presets for 江岸老街. Every fact printed on a design is quoted from the verified knowledge base of #23
(orders/23-oldstreet-guide/kb/buildings.json, each fact carries its sources); nothing here invents dates."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KB_DIR = ROOT / "orders" / "23-oldstreet-guide" / "kb"

STYLIZED_NOTE = "风格化纹样，非建筑测绘"

# motif keys understood by motifs.py:
#   arch   连续半圆拱窗（近代西式建筑常见构件，通用纹样）
#   brick  砖砌纹（顺砖错缝，通用纹样）
#   tea    茶叶（万里茶道）           dome  洋葱头穹顶（东正教堂别名“洋葱头”）
#   gate   厂门 + 斜向滑梯（平和打包厂：厚重工厂大门、棉花运送滑梯）
#   rail   铁轨（火车站）             date  大号日期字样
# Each preset lists (fact_id, short label) pairs; label text must literally appear in that fact.
PRESETS: list[dict] = [
    {"id": "lihuangpi", "name": "黎黄陂路", "en": "LIHUANGPI ROAD", "kb": ["ymca", "russochinese", "bagong"],
     "kicker": "汉口 · 江岸老街", "badge": "黎黄陂路", "year": None,
     "fact": "ymca.address", "motifs": ["arch", "brick"],
     "palette": {"paper": "#F3ECDF", "ink": "#1F2A3C", "c1": "#B9553A", "c2": "#DDA449", "c3": "#21405F"}},
    {"id": "bagong", "name": "巴公房子", "en": "BA GONG HOUSE", "kb": ["bagong"],
     "kicker": "江岸 · 鄱阳街", "badge": "巴公房子", "year": ("1910", "bagong.built"),
     "fact": "bagong.built", "motifs": ["arch", "brick", "tea"],
     "palette": {"paper": "#F4EBDC", "ink": "#2A201C", "c1": "#A53B27", "c2": "#D9A54E", "c3": "#1E4D49"}},
    {"id": "pinghe", "name": "平和打包厂", "en": "PINGHE PACKING PLANT", "kb": ["pinghe"],
     "kicker": "江岸 · 青岛路", "badge": "平和打包厂", "year": ("1905", "pinghe.built"),
     "fact": "pinghe.style", "motifs": ["gate", "brick"],
     "palette": {"paper": "#EFE8DA", "ink": "#23282E", "c1": "#A8432F", "c2": "#D7B36A", "c3": "#4A5A68"}},
    {"id": "bayi", "name": "八七会议会址", "en": "SITE OF THE AUGUST 7TH MEETING", "kb": ["bayi"],
     "kicker": "江岸 · 鄱阳街139号", "badge": "八七会议会址", "year": ("1927", "bayi.event"),
     "fact": "bayi.event", "motifs": ["date", "arch"], "solemn": True,
     "palette": {"paper": "#F3EADB", "ink": "#2B1B17", "c1": "#A3241D", "c2": "#CF9F3E", "c3": "#4A1F1A"}},
    {"id": "orthodox", "name": "汉口东正教堂", "en": "HANKOU ORTHODOX CHURCH", "kb": ["orthodox"],
     "kicker": "江岸 · 鄱阳街", "badge": "东正教堂", "year": None,
     "fact": "orthodox.style", "motifs": ["dome", "arch"],
     "palette": {"paper": "#F1EADB", "ink": "#1B2E2C", "c1": "#2F6B5D", "c2": "#D6A847", "c3": "#173431"}},
    {"id": "dazhimen", "name": "大智门火车站", "en": "DAZHIMEN RAILWAY STATION", "kb": ["dazhimen"],
     "kicker": "江岸 · 京汉街", "badge": "大智门火车站", "year": ("1903", "dazhimen.built"),
     "fact": "dazhimen.built", "motifs": ["rail", "arch"],
     "palette": {"paper": "#F0E9DC", "ink": "#1E2622", "c1": "#3E5F4A", "c2": "#C99A4B", "c3": "#2A3A33"}},
    {"id": "zhan", "name": "詹天佑故居", "en": "FORMER RESIDENCE OF ZHAN TIANYOU", "kb": ["zhan"],
     "kicker": "江岸 · 洞庭街65号", "badge": "詹天佑故居", "year": None,
     "fact": "zhan.style", "motifs": ["rail", "brick"],
     "palette": {"paper": "#F2EBDE", "ink": "#2A231F", "c1": "#8C4A32", "c2": "#D2A65A", "c3": "#34485A"}},
]

GENERIC_PALETTES = [
    {"paper": "#F3ECDF", "ink": "#22262E", "c1": "#B4573D", "c2": "#DBA54D", "c3": "#2B4A62"},
    {"paper": "#F1EBDD", "ink": "#1F2A27", "c1": "#3F6E62", "c2": "#D9A24A", "c3": "#22403B"},
    {"paper": "#F4EADA", "ink": "#2C2220", "c1": "#9E3C2E", "c2": "#C99B52", "c3": "#3B3E56"},
]


@lru_cache(None)
def kb() -> dict:
    blds = json.loads((KB_DIR / "buildings.json").read_text("utf-8"))
    srcs = {s["id"]: s for s in json.loads((KB_DIR / "sources.json").read_text("utf-8"))}
    facts = {f["id"]: {**f, "building": b["id"], "building_name": b["name"]} for b in blds for f in b["facts"]}
    return {"buildings": {b["id"]: b for b in blds}, "facts": facts, "sources": srcs}


def fact(fid: str) -> dict:
    f = kb()["facts"][fid]
    return {"id": fid, "zh": f["zh"], "building": f["building_name"],
            "sources": [{"id": s, "publisher": kb()["sources"][s]["publisher"], "title": kb()["sources"][s]["title"],
                         "url": kb()["sources"][s]["url"]} for s in f["src"]]}


def _preset_by_alias(text: str) -> dict | None:
    t = text.strip()
    for p in PRESETS:
        if t == p["name"] or t == p["id"]:
            return p
    for p in PRESETS:
        if p["name"] in t or t in p["name"]:
            return p
    for p in PRESETS:
        for bid in p["kb"][:1]:
            b = kb()["buildings"].get(bid)
            if b and any(a and (a in t) for a in b["aliases"] if len(a) >= 2):
                return p
    return None


def resolve(text: str) -> dict:
    """Typed theme → full theme dict (palette, motifs, KB-quoted facts). Unknown themes get generic motifs, no facts."""
    text = (text or "").strip()[:24] or "黎黄陂路"
    p = _preset_by_alias(text)
    if p:
        th = {k: v for k, v in p.items()}
        th["known"] = True
        th["facts"] = [fact(th["fact"])]
        if th.get("year"):
            y, fid = th["year"]
            assert y in kb()["facts"][fid]["zh"], (y, fid)
            th["facts"].append(fact(fid)) if fid != th["fact"] else None
            th["year_label"] = y
        else:
            th["year_label"] = None
        th["note"] = "图上文字史实均摘自知识库（#23 江岸老街讲解）并附出处；建筑元素为" + STYLIZED_NOTE + "。"
        return th
    idx = int(hashlib.sha1(text.encode("utf-8")).hexdigest(), 16)
    return {"id": "custom-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8], "name": text, "en": "JIANG'AN OLD STREETS",
            "kicker": "汉口 · 江岸老街", "badge": text, "year": None, "year_label": None, "fact": None, "facts": [],
            "motifs": ["arch", "brick"], "palette": GENERIC_PALETTES[idx % len(GENERIC_PALETTES)], "known": False,
            "note": f"知识库未收录「{text}」，图案只用通用老街纹样（拱窗、砖纹），不写任何史实或年份。"}


def preset_list() -> list[dict]:
    out = []
    for p in PRESETS:
        th = resolve(p["name"])
        out.append({"id": p["id"], "name": p["name"], "en": p["en"], "palette": p["palette"],
                    "fact": th["facts"][0]["zh"] if th["facts"] else ""})
    return out
