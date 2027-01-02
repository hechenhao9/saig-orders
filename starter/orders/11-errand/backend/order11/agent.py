"""豚豚用到大模型的两件事：听懂主人的一句话、替主人把话说得像人。

大模型不碰任何决定。它拿不到对方的规则和底线，也改不了钱、时间、地点：
这些在代码里算好，作为“要表达的意思”交给它润色；它说出的话里数字对不上，就弃用、退回固定句式并如实标注。
"""

from __future__ import annotations

import re
from datetime import datetime

from order11 import grounding, prompts
from order11.errand import CONTACT_WORDS, MAX_FEE
from order11.models import Student
from order11.schemas import Card, CardDraft
from order11.world import DORMS, PICKUPS, PLACES, walk_minutes
from saigkit.llm import LLM, LLMError, Provenance, system, user

# 只认 0-9：\d 会把颜文字里的泰文数字“๑”也算进去
_CONTACT = CONTACT_WORDS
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
)
_NUMBER = re.compile(r"[0-9]+(?::[0-9]+)?")


class NotAnErrand(ValueError):
    """主人说的不是一件跑腿的事。"""


def suggest_fee(pickup: str, dropoff: str) -> int:
    """主人没说给多少时的建议价：起步 2 分，每多走 4 分钟加 1 分。"""
    return min(MAX_FEE, 2 + walk_minutes(pickup, dropoff) // 4)


def default_deadline(now: datetime) -> str:
    """主人没说几点前：默认 40 分钟后，取整到 5 分钟。"""
    minutes = min(23 * 60 + 55, now.hour * 60 + now.minute + 40)
    minutes -= minutes % 5
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def parse_card(llm: LLM, owner: Student, text: str, now: datetime) -> tuple[Card, list[str], Provenance]:
    """一句话 → 任务卡。返回（任务卡，主人没说由我们补上的字段，来源）。"""
    context = "\n".join(
        [
            f"现在是 {now:%H:%M}。主人住在{owner.dorm}。",
            f"可以取东西的地点：{'、'.join(PICKUPS)}",
            f"可以送达的地点：{'、'.join([*DORMS, '图书馆'])}",
            "",
            f"主人说：{text}",
        ]
    )
    parsed = llm.structured([system(prompts.PARSE), user(context)], CardDraft, purpose="听懂主人的话")
    draft = parsed.value
    if not draft.is_errand or not draft.item:
        raise NotAnErrand("这句话不像是要找人帮忙带东西。试试说“帮我从二食堂带份饭到宿舍，十二点半前”。")

    # 钱、时间、地点：模型填的要在原话里找得到依据（见 grounding.py）
    said = grounding.places_said(text)
    pickup, fixed_pickup = grounding.settle(draft.pickup, [p for p in said if p in PICKUPS])
    if pickup is None:
        raise NotAnErrand(f"没听出来去哪取。可以去的地方有：{'、'.join(PICKUPS)}。")
    dropoff, fixed_dropoff = grounding.settle(draft.dropoff, [p for p in said if p != pickup])
    deadline, fixed_deadline = grounding.settle(draft.deadline, grounding.deadlines_said(text, now))
    fee, fixed_fee = grounding.settle(draft.fee, grounding.fees_said(text))
    corrected = [
        name
        for name, fixed in (
            ("取的地点", fixed_pickup),
            ("送的地点", fixed_dropoff),
            ("时间", fixed_deadline),
            ("跑腿费", fixed_fee),
        )
        if fixed
    ]

    guessed = []
    if dropoff is None:
        dropoff = owner.dorm
        guessed.append("dropoff")
    if deadline is None:
        deadline = default_deadline(now)
        guessed.append("deadline")
    if fee is None:
        fee = suggest_fee(pickup, dropoff)
        guessed.append("fee")
    note = draft.note if _clean(draft.note) else ""
    card = Card(item=draft.item, pickup=pickup, dropoff=dropoff, deadline=deadline, fee=fee, note=note)
    provenance = parsed.provenance
    if corrected:
        reason = f"大模型填的{'、'.join(corrected)}在原话里找不到依据，已按原话核对"
        provenance = provenance.model_copy(update={"fallback_reason": reason})
    return card, guessed, provenance


def _clean(text: str) -> bool:
    """备注里不许出现联系方式和长串数字（手机号、学号）。"""
    return not any(word in text for word in _CONTACT) and not re.search(r"[0-9]{5,}", text)


def speak(llm: LLM, persona: str, meaning: str, *, purpose: str) -> tuple[str, Provenance]:
    """把“要表达的意思”按性格说成一句话。

    大模型出错，或者说出的话里多了、少了、改了数字，就用原意本身，并标注不是 AI 写的。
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
    if sorted(_NUMBER.findall(text)) != sorted(_NUMBER.findall(meaning)):
        return meaning, Provenance.rule("大模型说的话里数字和约定对不上，用了固定句式")
    if any(word in text and word not in meaning for word in _CONTACT):
        return meaning, Provenance.rule("大模型说的话里出现了联系方式，用了固定句式")
    if any(word in text and word not in meaning for word in _LOADED) or len(text) > len(meaning) * 1.6 + 12:
        return meaning, Provenance.rule("大模型说的话比原意多了内容，用了固定句式")
    if any(place in meaning and place not in text for place in PLACES):
        return meaning, Provenance.rule("大模型说的话里地点和约定对不上，用了固定句式")
    return text, result.provenance
