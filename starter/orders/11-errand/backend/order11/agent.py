"""豚豚用到大模型的两件事：听懂主人的一句话、替主人把话说得像人。

大模型不碰任何决定。它拿不到对方的规则和底线，也改不了钱、时间、地点：
这些在代码里算好，作为“要表达的意思”交给它润色；它说出的话里数字对不上，就弃用、退回固定句式并如实标注。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from order11 import grounding, hygiene, prompts
from order11.errand import MAX_FEE
from order11.schemas import Card, CardDraft
from order11.world import DORMS, PICKUPS, PLACES, walk_minutes
from saigkit.llm import LLM, LLMError, Provenance, system, user

DROPOFFS = [*DORMS, "图书馆"]  # 可以送达的地点

# 会改变意思的说法：原意里没有、润色后却冒出来，就当作大模型加了戏
_LOADED = (
    "不用",
    "不需要",
    "无需",
    "最低",
    "底线",
    "保证",
    "肯定能",
    "免费",
    "再加",
    "另外",
    "顺便",
    "其实",
    "私下",
    "直接转",
    "已经确认",
    "已确认",
    "担保",
)
_NEGATIONS = ("不", "别", "没", "未", "无")
# 数字连同后面紧跟的单位。只认 0-9：\d 会把颜文字里的泰文数字“๑”也算进去
_QUANTITY = re.compile(r"([0-9]+(?::[0-9]+)?)\s*(分钟|分|点|位|轮|星|前)?")
_SLOTS = re.compile(r"⟦[^⟧]+⟧")


class CannotCard(ValueError):
    """这句话整理不成一张能发出去的任务卡。说明里写的是主人该怎么改。"""


class NotAnErrand(CannotCard):
    """主人说的不是一件跑腿的事。"""


@dataclass(frozen=True)
class Parsed:
    """一句话整理出来的结果。"""

    card: Card
    guessed: list[str]  # 主人没说、由豚豚补上的字段
    notes: list[str]  # 豚豚改过大模型或者替主人做了什么，一条一句，原样给主人看
    code: str  # 取件码：不在任务卡里，成交后只给接单的人看
    provenance: Provenance


def suggest_fee(pickup: str, dropoff: str) -> int:
    """主人没说给多少时的建议价：起步 2 分，每多走 4 分钟加 1 分。"""
    return min(MAX_FEE, 2 + walk_minutes(pickup, dropoff) // 4)


def default_deadline(now: datetime) -> str:
    """主人没说几点前：默认 40 分钟后，往后取整到 5 分钟（跨过零点就是第二天凌晨）。"""
    minutes = now.hour * 60 + now.minute + 40
    minutes += -minutes % 5
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def parse_card(llm: LLM, dorm: str, said: str, now: datetime) -> Parsed:
    """一句话 → 任务卡。这里不碰数据库，调用大模型时不用占着写锁。"""
    text, code = grounding.take_code(said)  # 取件码先拿走：大模型和被问到的同学都看不到
    context = "\n".join(
        [
            f"现在是 {now:%H:%M}。主人住在{dorm}。",
            f"可以取东西的地点：{'、'.join(PICKUPS)}",
            f"可以送达的地点：{'、'.join(DROPOFFS)}",
            "",
            f"主人说：{text}",
        ]
    )
    parsed = llm.structured([system(prompts.PARSE), user(context)], CardDraft, purpose="听懂主人的话")
    draft = parsed.value
    if not draft.is_errand or not draft.item:
        raise NotAnErrand("这句话不像是要找人帮忙带东西。试试说“帮我从二食堂带份饭到宿舍，十二点半前”。")

    notes: list[str] = []
    guessed: list[str] = []

    # 品名、钱、时间、地点：大模型填的要在原话里找得到依据（见 grounding.py）
    item = grounding.item_said(draft.item, text)
    if item is None:
        item = draft.item.strip()
        guessed.append("item")
        notes.append(f"“{item}”是豚豚概括的，你的原话里没有这几个字，请核对")
    elif item != draft.item.strip():
        notes.append(f"品名按你的原话写成了“{item}”")

    def check(label: str, said: Sequence[object], unit: str = "") -> None:
        """原话里这一项有不止一个说法：已经按先说的填了，这里提醒主人看一眼。"""
        options = grounding.several(list(said))
        if options:
            listed = "、".join(f"{option}{unit}" for option in options)
            notes.append(f"你的话里{label}有不止一个说法（{listed}），先按第一个填了，请核对")

    places = grounding.places_said(text)
    # 图书馆既能取也能送。话里另有只能取的地方（食堂、驿站、超市）时，图书馆是送达点，不算第二个取货点
    only_pickup = [p for p in places if p in PICKUPS and p not in DROPOFFS]
    pickups = only_pickup or [p for p in places if p in PICKUPS]
    pickup, fixed = grounding.settle(draft.pickup, pickups)
    check("去哪取", pickups)
    if pickup is None:
        raise CannotCard(f"没听出来去哪取。可以去的地方有：{'、'.join(PICKUPS)}。")
    if fixed:
        notes.append(f"取的地点按你的原话填了{pickup}")
    nowhere = grounding.unknown_dropoff(text)
    if nowhere:
        raise CannotCard(f"“{nowhere}”不在可以送达的地点里。可以送到：{'、'.join(DROPOFFS)}。")
    dropoffs = [p for p in places if p in DROPOFFS and p not in pickups]
    dropoff, fixed = grounding.settle(draft.dropoff, dropoffs)
    check("送到哪", dropoffs)
    if dropoff is None:
        dropoff = dorm
        if not grounding.says_home(text):
            guessed.append("dropoff")
    elif fixed:
        notes.append(f"送的地点按你的原话填了{dropoff}")

    deadlines = grounding.deadlines_said(text, now)
    deadline, fixed = grounding.settle(draft.deadline, deadlines)
    check("最晚时间", deadlines)
    if deadline is None:
        deadline = default_deadline(now)
        guessed.append("deadline")
    elif fixed:
        notes.append(f"时间按你的原话填了 {deadline}")

    fees = grounding.fees_said(text)
    fee, fixed = grounding.settle(draft.fee, fees)
    check("跑腿费", fees, " 分")
    if fee is None:
        fee = suggest_fee(pickup, dropoff)
        guessed.append("fee")
    elif fixed:
        notes.append(f"跑腿费按你的原话填了 {fee} 分")
    goods_options = grounding.goods_said(text)
    goods, fixed = grounding.settle(draft.goods, goods_options)
    check("代垫的东西钱", goods_options, " 分")
    if goods is None:
        goods = 0
    elif fixed:
        notes.append(f"代垫的东西钱按你的原话填了 {goods} 分")
    if fee > MAX_FEE or fee + goods > MAX_FEE:  # 说多了就明说，不悄悄改成上限
        raise CannotCard(
            f"一单最多 {MAX_FEE} 分（跑腿费加代垫的东西钱）。你说的是跑腿费 {fee} 分"
            + (f"、代垫 {goods} 分" if goods else "")
            + "，请改小一点再说一遍。"
        )

    note = draft.note.strip()
    if note and (hygiene.problem(note) or grounding.item_said(note, text) is None):
        notes.append("备注没带上：里面有联系方式、长串数字，或者不是你的原话")
        note = ""
    if code:
        notes.append("取件码不写进任务卡，成交后只给接单的同学看")
    try:
        card = Card(
            item=item, pickup=pickup, dropoff=dropoff, deadline=deadline, fee=fee, goods=goods, note=note
        )
    except ValidationError as exc:
        raise CannotCard(_first_problem(exc)) from exc
    provenance = parsed.provenance
    if notes:
        provenance = provenance.model_copy(update={"fallback_reason": "；".join(notes)})
    return Parsed(card=card, guessed=guessed, notes=notes, code=code, provenance=provenance)


def _first_problem(exc: ValidationError) -> str:
    return str(exc.errors()[0]["msg"]).removeprefix("Value error, ")


def _quantities(text: str) -> list[str]:
    """一句话里的每个数，连同它后面的单位一起（“2 分”和“2 分钟”不是一回事）。"""
    return sorted(f"{number}{unit}" for number, unit in _QUANTITY.findall(text))


def speak(llm: LLM, persona: str, meaning: str, *, purpose: str) -> tuple[str, Provenance]:
    """把“要表达的意思”按性格说成一句话。

    大模型说出来的话要和原意逐项对得上，任何一项对不上就用原意本身，并标注不是 AI 写的：
    数字连同单位、地点、句子里的“空”（见 engine.ITEM）、“主人”出现的次数、否定词的个数都不能变，
    不能多出会改变意思的说法和联系方式，也不能比原意长太多。
    这道检查只是让话不走样；主人拿主意看的是话下面那几行结构化的“钱、时间、地点、对象”，不靠这句话。
    """
    style = prompts.PERSONAS.get(persona, prompts.PERSONAS["warm"])
    try:
        result = llm.chat(
            [system(prompts.SPEAK), user(f"性格：{style}\n要表达的意思：{meaning}")],
            purpose=purpose,
            temperature=0.7,
        )
    except LLMError as exc:
        return meaning, Provenance.rule(f"大模型没说成（{exc.code}），用了固定句式")
    text = result.text.strip().strip('“”"')
    if not text or len(text) > 200:
        return meaning, Provenance.rule("大模型说得太长或是空的，用了固定句式")
    if _quantities(text) != _quantities(meaning):
        return meaning, Provenance.rule("大模型说的话里数字或单位和约定对不上，用了固定句式")
    if any(text.count(slot) != meaning.count(slot) for slot in _SLOTS.findall(meaning)) or len(
        _SLOTS.findall(text)
    ) != len(_SLOTS.findall(meaning)):
        return meaning, Provenance.rule("大模型动了句子里留给原文的位置，用了固定句式")
    if hygiene.problem(text) and not hygiene.problem(meaning):
        return meaning, Provenance.rule("大模型说的话里出现了联系方式，用了固定句式")
    if any(word in text and word not in meaning for word in _LOADED) or len(text) > len(meaning) * 1.6 + 12:
        return meaning, Provenance.rule("大模型说的话比原意多了内容，用了固定句式")
    if sum(text.count(word) for word in _NEGATIONS) != sum(meaning.count(word) for word in _NEGATIONS):
        return meaning, Provenance.rule("大模型说的话里肯定和否定变了，用了固定句式")
    if text.count("主人") < meaning.count("主人"):
        return meaning, Provenance.rule("大模型把“谁的主人”说丢了，用了固定句式")
    if any(place in meaning and place not in text for place in PLACES):
        return meaning, Provenance.rule("大模型说的话里地点和约定对不上，用了固定句式")
    return text, result.provenance
