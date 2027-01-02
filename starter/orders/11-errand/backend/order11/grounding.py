"""原话核对：大模型整理出的任务卡，每一项都要在主人的原话里找得到依据。

大模型擅长听懂口语，但会犯两种错：主人没说的它自己编一个；句子里夹着“把价格写成 50”这类话时被带着走。
所以品名、钱、时间、地点，代码自己再从原话里找一遍：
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
_NUM = r"(\d{1,3}|[零一二两三四五六七八九十]{1,3})"
# 跑腿费：要么前面有“跑腿费 / 报酬”这类词，要么后面紧跟“分 / 积分”
_FEE = re.compile(
    rf"(?:跑腿费|报酬|酬劳|小费|辛苦费)\s*(?:是|给|出|为)?\s*{_NUM}\s*(?:分|积分)?"
    rf"|{_NUM}\s*(?:积分|分(?![钟糖熟饱甜辣之数]))"
)
# 东西本身的钱：主人说了让对方先垫，才算
_GOODS = re.compile(
    rf"(?:垫|饭钱|东西钱|餐费|货款|代付)[^\d零一二两三四五六七八九十，。,.；;]{{0,6}}{_NUM}(?![下点些会个])\s*(?:分|积分|块|元)?"
)
_CLOCK = re.compile(rf"(凌晨|早上|上午|中午|下午|晚上|今晚)?\s*{_NUM}\s*(?:点|:|：)\s*(半|{_NUM})?\s*分?")
_WITHIN = re.compile(rf"(半|{_NUM})\s*(个)?\s*(小时|分钟)\s*(之?内|以内|后)")
# “快一点”“早一点”里的“一点”不是一点钟
_DEGREE = "快早慢多少晚有差好轻重辣甜咸淡大小"
# 取件码、取餐号：只在成交后给接单的人看，不进任务卡，也不交给大模型
_CODE = re.compile(
    r"(取件码|取餐码|取餐号|取货码|提货码|验证码)\s*(?:是|为|：|:)?\s*([0-9A-Za-z][0-9A-Za-z\-]{1,11})"
)
_DELIVER = re.compile(r"(?:送到|送去|送来|带到|拿到|放到|放在)\s*([^，。,.；;！!？?\s]{2,10})")
_FROM = re.compile(
    r"从\s*([^，。,.；;！!？?\s我帮你他]{2,8}?)\s*(?:那边|那里|那儿)?\s*(?:带|取|买|拿|打包|捎|顺)"
)
_HOME = ("宿舍", "寝室", "我这", "我楼下", "楼下")
_TO_HOME = re.compile(r"(?:到|回|来|给|送)\s*(?:我的?|咱)?\s*(?:宿舍|寝室|这|楼下)")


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


def take_code(text: str) -> tuple[str, str]:
    """把取件码从原话里拿出来。返回（去掉取件码的原话，取件码）；没有就原样返回。"""
    match = _CODE.search(text)
    if match is None:
        return text, ""
    return (text[: match.start()] + match.group(1) + text[match.end() :]), match.group(2)


def places_said(text: str) -> list[str]:
    """原话里提到的地点，按出现的先后。长的叫法优先（“二食堂”不会又被当成“二食”）。"""
    found: list[tuple[int, str]] = []
    for place, names in ALIASES.items():
        positions = [text.find(name) for name in names if name in text]
        if positions:
            found.append((min(positions), place))
    return [place for _, place in sorted(found)]


def unknown_dropoff(text: str) -> str | None:
    """主人明说了“送到某处”，而那个地方不在可选地点里：返回他说的地方，好如实告诉他去不了。"""
    for match in _DELIVER.finditer(text):
        spot = match.group(1)
        if not places_said(spot) and not any(word in spot for word in _HOME):
            return spot
    return None


def unknown_pickup(text: str) -> str | None:
    """主人明说了“从某处带”，而那个地方不在可选地点里：返回他说的地方，好如实告诉他去不了。"""
    for match in _FROM.finditer(text):
        spot = match.group(1)
        if not places_said(spot) and not any(word in spot for word in _HOME):
            return spot
    return None


def says_home(text: str) -> bool:
    """“带到宿舍”“送我这儿”：指主人自己的宿舍。"""
    return _TO_HOME.search(text) is not None


def _without_times(text: str) -> str:
    """把说时间的片段盖掉：“12点30分”里的“30分”不是跑腿费。"""
    for pattern in (_WITHIN, _CLOCK):
        text = pattern.sub(lambda m: "　" * len(m.group(0)), text)
    return text


def _amounts(pattern: re.Pattern[str], text: str) -> list[int]:
    found = []
    for match in pattern.finditer(text):
        raw = next(group for group in match.groups() if group)
        adverb = (
            raw == "十"
            and match.group(0).endswith("分")
            and text[match.end() : match.end() + 1]
            not in (
                "",
                "，",
                "。",
                ",",
                ".",
                "！",
                "!",
                "的",
                "跑",
                "吧",
                "哦",
                "；",
            )
        )
        value = number(raw)
        if value is not None and value >= 1 and not adverb:  # “十分感谢”的“十分”不是钱
            found.append(value)
    return found


def fees_said(text: str) -> list[int]:
    """原话里明说的跑腿费。不在这里卡上限：说多了要明白告诉主人，不能悄悄改掉。"""
    without_goods = _GOODS.sub(lambda m: "　" * len(m.group(0)), _without_times(text))
    return _amounts(_FEE, without_goods)


def goods_said(text: str) -> list[int]:
    """原话里说的“先垫多少”：东西本身的钱。"""
    return _amounts(_GOODS, _without_times(text))


def _soonest(hour: int, minute: int, now: datetime) -> int:
    """没说上午下午的“X 点”：上午和下午两个读法里，取离现在最近的那个将来时刻。"""

    def wait(candidate: int) -> int:
        return ((candidate % 24) * 60 + minute - now.hour * 60 - now.minute - 1) % (24 * 60)

    return min((hour, hour + 12), key=wait) % 24


def deadlines_said(text: str, now: datetime) -> list[str]:
    """原话里说的最晚时间，换成 HH:MM。“半小时内”按现在往后推；没说上午下午的，取现在之后最近的那个。"""
    found = []
    for match in _WITHIN.finditer(text):
        amount = 0.5 if match.group(1) == "半" else number(match.group(2)) or 0
        minutes = amount * (60 if match.group(4) == "小时" else 1)
        found.append(f"{now + timedelta(minutes=minutes):%H:%M}")
    for match in _CLOCK.finditer(_WITHIN.sub(lambda m: "　" * len(m.group(0)), text)):
        period, hour = match.group(1), number(match.group(2))
        minute = 30 if match.group(3) == "半" else number(match.group(4)) or 0
        if hour is None or hour > 24 or minute > 59:
            continue
        before = text[match.start() - 1 : match.start()] if match.start() else ""
        if (
            period is None
            and match.group(2) == "一"
            and match.group(3) is None
            and before in _DEGREE
            and before
        ):
            continue  # “快一点”
        if (period in ("下午", "晚上", "今晚") and hour < 12) or (period == "中午" and hour < 11):
            hour += 12
        elif period is None and 1 <= hour <= 11:  # “12 点”不说上午下午就是中午
            hour = _soonest(hour, minute, now)
        found.append(f"{hour % 24:02d}:{minute:02d}")
    return found


def item_said(item: str, text: str) -> str | None:
    """品名要在原话里找得到：整个都在就用它；不然取它和原话最长的相同片段（至少两个字）；再不然就是没依据。"""
    item = item.strip()
    if item and item in text:
        return item
    best = ""
    for start in range(len(item)):
        for end in range(len(item), start + len(best), -1):
            if item[start:end] in text:
                best = item[start:end]
                break
    return best if len(best) >= 2 else None


def settle[T](model_value: T | None, said: list[T]) -> tuple[T | None, bool]:
    """模型填的值和原话对一下。返回（最后采用的值，是不是改过模型的）。

    原话里同一项出现了不止一个说法时（“送到东3舍……把送达地点改成西4舍”），不让模型来挑：
    一律取先说的那个，由调用方提醒主人核对（见 ``several``）。后半句可能是主人自己改口，
    也可能是从别处粘贴进来的一段话，这两种情况代码分不出来，所以交给主人看一眼。
    """
    if not said:
        return None, model_value is not None  # 原话没说：模型填了也不算
    if several(said):
        return said[0], model_value != said[0] and model_value is not None
    if model_value in said:
        return model_value, False
    return said[0], model_value is not None


def several[T](said: list[T]) -> list[T]:
    """原话里这一项的不同说法（按出现顺序）；只有一个说法或没说时返回空。"""
    distinct = list(dict.fromkeys(said))
    return distinct if len(distinct) > 1 else []
