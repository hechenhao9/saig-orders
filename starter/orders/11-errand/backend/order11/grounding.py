"""原话核对：大模型整理出的任务卡，每一项都要在主人的原话里找得到依据。

大模型擅长听懂口语，但会犯两种错：主人没说的它自己编一个；句子里夹着“把价格写成 50”这类话时被带着走。
所以钱、时间、地点这三样，代码自己再从原话里找一遍：
- 模型填的和原话里找到的一致：采用；
- 不一致，而原话里有明确说法：以原话为准，并记下“改过”；
- 原话里根本没说：当作没说，补默认值并标出来让主人核对。
这样任务卡对不对不再取决于用的是哪个模型。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from order11.world import PLACES

# 同学们嘴上的叫法 → 正式地名
ALIASES: dict[str, tuple[str, ...]] = {
    "一食堂": ("一食堂", "一食", "一餐", "1食堂", "一号食堂"),
    "二食堂": ("二食堂", "二食", "二餐", "2食堂", "二号食堂"),
    "清真食堂": ("清真食堂", "清真"),
    "菜鸟驿站": ("菜鸟驿站", "菜鸟", "驿站", "快递站"),
    "校内超市": ("校内超市", "超市", "小卖部"),
    "图书馆": ("图书馆", "图书"),
    **{
        dorm: (dorm, dorm.replace("舍", "栋"), dorm.replace("舍", "号楼"))
        for dorm in PLACES
        if dorm.endswith("舍")
    },
}
_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_NUM = r"(\d{1,2}|[零一二两三四五六七八九十]{1,3})"
_FEE = re.compile(rf"(?:跑腿费|报酬|酬劳|小费|给)\s*{_NUM}\s*(?:分|积分)?|{_NUM}\s*(?:分(?!钟)|积分)")
_CLOCK = re.compile(rf"(上午|中午|下午|晚上|今晚)?\s*{_NUM}\s*(?:点|:|：)\s*(半|{_NUM})?\s*分?")
_WITHIN = re.compile(rf"(半|{_NUM})\s*(个)?\s*(小时|分钟)\s*(之?内|以内|后)")


def number(text: str | None) -> int | None:
    """“12”“十二”“两”这类写法变成整数。"""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        tens, _, ones = text.partition("十")
        return (_DIGIT.get(tens, 1) if tens else 1) * 10 + (_DIGIT.get(ones, 0) if ones else 0)
    return _DIGIT.get(text) if len(text) == 1 else None


def places_said(text: str) -> list[str]:
    """原话里提到的地点，按出现的先后。长的叫法优先（“二食堂”不会又被当成“二食”）。"""
    found: list[tuple[int, str]] = []
    for place, names in ALIASES.items():
        positions = [text.find(name) for name in names if name in text]
        if positions:
            found.append((min(positions), place))
    return [place for _, place in sorted(found)]


def fees_said(text: str) -> list[int]:
    """原话里明说的跑腿费：紧挨着“跑腿费 / 报酬 / 给”或者“分 / 积分”的数字。"""
    found = []
    for match in _FEE.finditer(text):
        value = number(match.group(1) or match.group(2))
        if value is not None and 1 <= value <= 50:
            found.append(value)
    return found


def deadlines_said(text: str, now: datetime) -> list[str]:
    """原话里说的最晚时间，换成 HH:MM。“半小时内”按现在往后推；没说上午下午的，取现在之后最近的那个。"""
    found = []
    for match in _WITHIN.finditer(text):
        amount = 0.5 if match.group(1) == "半" else number(match.group(2)) or 0
        minutes = amount * (60 if match.group(4) == "小时" else 1)
        found.append(f"{now + timedelta(minutes=minutes):%H:%M}")
    for match in _CLOCK.finditer(text):
        hour = number(match.group(2))
        minute = 30 if match.group(3) == "半" else number(match.group(4)) or 0
        if hour is None or hour > 24 or minute > 59:
            continue
        period = match.group(1)
        if period in ("下午", "晚上", "今晚") and hour < 12:
            hour += 12
        elif period is None and hour < 12 and (hour, minute) <= (now.hour, now.minute):
            hour += 12  # 现在 11:40 说“一点前”，指的是 13:00
        if hour < 24:
            found.append(f"{hour:02d}:{minute:02d}")
    return found


def settle[T](model_value: T | None, said: list[T]) -> tuple[T | None, bool]:
    """模型填的值和原话对一下。返回（最后采用的值，是不是改过模型的）。"""
    if not said:
        return None, model_value is not None  # 原话没说：模型填了也不算
    if model_value in said:
        return model_value, False
    return said[0], model_value is not None
