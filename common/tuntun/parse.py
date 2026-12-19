"""一句话 -> 任务卡（要什么、从哪取、送到哪、几点前、愿意付多少跑腿费）。

规则解析，离线可用；猜出来的字段会标在 assumed 里，主人确认前都能改。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import world

CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}
NUM = r"(\d+(?:\.\d+)?|[零一二两三四五六七八九十半]+)"


def cn2num(s: str) -> float:
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    if s == "半":
        return 0.5
    if "十" in s:
        a, _, b = s.partition("十")
        return (CN.get(a, 1) if a else 1) * 10 + (CN.get(b, 0) if b else 0)
    v = 0
    for ch in s:
        v = v * 10 + CN.get(ch, 0)
    return v


TYPE_WORDS = [
    ("取快递", ["快递", "包裹", "取件", "驿站"]),
    ("打印", ["打印", "复印", "扫描"]),
    ("带饭", ["饭", "面", "粉", "饺子", "包子", "盒饭", "外卖", "早餐", "午饭", "晚饭", "夜宵", "热干面", "米线", "食堂"]),
    ("代买", ["买", "奶茶", "水", "零食", "咖啡", "药"]),
]
DEFAULT_PICKUP = {"取快递": "快递站", "打印": "文印店", "代买": "超市", "带饭": "一食堂"}


def _type(text: str) -> str:
    for t, words in TYPE_WORDS:
        if any(w in text for w in words):
            return t
    return "代买"


def _item(text: str, ttype: str) -> str:
    m = re.search(r"(?:带|买|取|打印|拿|捎)(?:一|1|两|2|几)?(?:份|个|杯|瓶|件|张|盒|碗)?(.{1,12}?)(?:回|到|送|，|,|。|；|！|!|\?|？|吗|呗|啊|$)", text)
    item = (m.group(1) if m else "").strip(" 的了")
    for p in world.find_place(item):
        item = item.replace(p[1], "")
    item = re.sub(r"^(?:从|在|去)", "", item).strip(" 的")
    if item in ("饭", "个"):
        item = ""
    if not item:
        item = {"带饭": "一份饭", "取快递": "一个快递", "打印": "一份资料", "代买": "一件东西"}[ttype]
    if ttype == "取快递" and "快递" not in item and "包裹" not in item:
        item = "快递" if item in ("个", "") else item
    return item


def _places(text: str, ttype: str, home: str) -> tuple[str, str, list[str]]:
    assumed = []
    hits = world.find_place(text)
    pickup = dropoff = None
    for pos, name in hits:
        before = text[max(0, pos - 3):pos]
        if re.search(r"(到|回|送|至|去)$", before) and name in world.DORMS + ["图书馆", "教学楼A", "教学楼B", "体育馆", "南门", "北门"]:
            dropoff = name
        elif re.search(r"(从|在|去)$", before) and pickup is None:
            pickup = name
        elif pickup is None and name not in world.DORMS:
            pickup = name
        elif dropoff is None:
            dropoff = name
    if pickup is None:
        pickup = DEFAULT_PICKUP[ttype]
        if ttype == "带饭":
            pickup = min(world.CANTEENS, key=lambda c: world.walk(c, dropoff or home))
        assumed.append("pickup")
    if dropoff is None:
        dropoff = home
        assumed.append("dropoff")
    return pickup, dropoff, assumed


def _deadline(text: str, now: datetime) -> tuple[datetime, bool]:
    m = re.search(NUM + r"\s*(分钟|小时|个小时|个钟)\s*(?:内|以内|之内)", text)
    if m:
        n = cn2num(m.group(1))
        return now + (timedelta(minutes=n) if m.group(2) == "分钟" else timedelta(hours=n)), False
    if "半小时" in text:
        return now + timedelta(minutes=30), False
    m = re.search(r"(早上|上午|中午|下午|晚上|傍晚)?\s*" + NUM + r"\s*(?:点|:|：)\s*(半|\d{1,2})?\s*(?:分)?\s*(?:前|之前|以前|左右|到)?", text)
    if m and not re.search(NUM + r"\s*点\s*(?:积分|分钱)", m.group(0)):
        h = cn2num(m.group(2))
        mm = 30 if m.group(3) == "半" else int(m.group(3) or 0)
        if m.group(1) in ("下午", "晚上", "傍晚") and h < 12:
            h += 12
        elif m.group(1) is None and h < 7:
            h += 12
        if 0 <= h < 24:
            t = now.replace(hour=int(h), minute=mm, second=0, microsecond=0)
            if t <= now and m.group(1) is None and h < 12:
                t = t.replace(hour=int(h) + 12)  # 傍晚说“8点前”指 20:00
            if t <= now:
                t += timedelta(days=1)
            return t, False
    return now + timedelta(hours=1), True


def _fee(text: str) -> float | None:
    m = re.search(r"(?:跑腿费|辛苦费|给|付|出)\s*" + NUM + r"\s*(?:个)?\s*(?:积分|分|元|块|块钱)?", text)
    if m:
        return cn2num(m.group(1))
    m = re.search(NUM + r"\s*(?:个)?\s*(?:积分|元|块钱|块)", text)
    if m:
        return cn2num(m.group(1))
    return None


def suggest_fee(pickup: str, dropoff: str) -> int:
    return int(min(20, 3 + world.walk(pickup, dropoff) / 300))


def parse(text: str, home: str, now: datetime) -> dict:
    t = text.strip()
    ttype = _type(t)
    item = _item(t, ttype)
    pickup, dropoff, assumed = _places(t, ttype, home)
    deadline, guessed = _deadline(t, now)
    if guessed:
        assumed.append("deadline")
    fee = _fee(t)
    if fee is None:
        fee = suggest_fee(pickup, dropoff)
        assumed.append("fee")
    notes = "；".join(re.findall(r"(不要[^，,。\s]+|别放[^，,。\s]+|多放[^，,。\s]+|加[^，,。\s\d]{1,4}|少[^，,。\s]{1,4}|微辣|不辣|特辣)", t))
    return {
        "type": ttype, "item": item, "pickup": pickup, "dropoff": dropoff,
        "handoff": f"{dropoff}楼下" if dropoff in world.DORMS else dropoff,
        "deadline": deadline.isoformat(timespec="minutes"), "fee": round(fee, 1),
        "notes": notes, "distance_m": world.walk(pickup, dropoff), "assumed": assumed, "source": t,
    }


TYPES = ("带饭", "取快递", "打印", "代买")


def ai_parse(text: str, home: str, now: datetime) -> dict:
    """大模型理解主人的一句话：规则先整理任务卡，规则只能猜（地点、类型、东西）的字段交给大模型从校园地点表里选。

    大模型只能从地点表 / 类型表里选；跑腿费数字必须出现在原话里；其余（距离、截止时间、上限）仍由规则算。
    """
    card = parse(text, home, now)
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from saig import llm  # noqa: PLC0415

    if not llm.enabled():
        return card
    nodes = list(world.NODES)
    data = llm.chat_json([
        {"role": "system", "content": "你是校园互助智能体“豚豚”，把主人的一句话整理成跑腿任务卡。"
                                      f"校园地点只能从这些里选：{'、'.join(nodes)}（宿舍楼是 1栋…8栋，主人住 {home}）。"
                                      f"类型只能是：{'、'.join(TYPES)}。原话没说的填 null。只输出 JSON："
                                      "{\"type\": \"类型\", \"item\": \"要带/买/取的东西，10字内\", \"pickup\": \"取货地点\", "
                                      "\"dropoff\": \"送达地点（没说就是主人宿舍）\", \"fee\": 原话里给的跑腿费数字或null, \"notes\": \"口味等备注\"}"},
        {"role": "user", "content": text[:200]}], temperature=0, max_tokens=200, order="11", purpose="理解求助")
    if not isinstance(data, dict):
        return card
    changed = []
    if data.get("type") in TYPES and data["type"] != card["type"]:
        card["type"] = data["type"]
        changed.append("type")
    for k in ("pickup", "dropoff"):
        v = data.get(k)
        if v in world.NODES and v != card[k] and k in card["assumed"]:
            card[k] = v
            card["assumed"] = [a for a in card["assumed"] if a != k]
            changed.append(k)
    it = str(data.get("item") or "").strip()[:12]
    if it and it != card["item"] and any(ch in text for ch in it):
        card["item"] = it
        changed.append("item")
    try:
        fee = float(data.get("fee")) if data.get("fee") is not None else None
    except (TypeError, ValueError):
        fee = None
    if fee and "fee" in card["assumed"] and (f"{fee:g}" in text):
        card["fee"] = round(fee, 1)
        card["assumed"].remove("fee")
        changed.append("fee")
    nt = str(data.get("notes") or "").strip()[:30]
    if nt and not card["notes"] and all(w in text for w in re.findall(r"[\u4e00-\u9fa5]{2,}", nt)[:3]):
        card["notes"] = nt
    if changed and ("pickup" in changed or "dropoff" in changed):
        card["handoff"] = f"{card['dropoff']}楼下" if card["dropoff"] in world.DORMS else card["dropoff"]
        card["distance_m"] = world.walk(card["pickup"], card["dropoff"])
    card["ai"] = {"model": llm.status()["model"], "changed": changed}
    return card
