"""豚豚用到大模型的两件事：听懂主人的一句话、替主人把话说得像人。

大模型不碰任何决定。它拿不到对方的规则和底线，也改不了钱、时间、地点：
这些在代码里算好，作为“要表达的意思”交给它润色；它说出的话里数字对不上，就弃用、退回固定句式并如实标注。
"""

from __future__ import annotations

import re
from datetime import datetime

from order11 import prompts
from order11.errand import MAX_FEE
from order11.models import Student
from order11.schemas import Card, CardDraft
from order11.world import DORMS, PICKUPS, PLACES, walk_minutes
from saigkit.llm import LLM, LLMError, Provenance, system, user

_NUMBER = re.compile(r"\d+(?::\d+)?")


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
        raise NotAnErrand("这句话不像是要找人帮忙带东西。试试说“帮我从二食堂带份饭到宿舍，十二点前”。")
    if draft.pickup not in PLACES:
        raise NotAnErrand(f"没听出来去哪取。可以去的地方有：{'、'.join(PICKUPS)}。")

    guessed = []
    dropoff, deadline, fee = draft.dropoff, draft.deadline, draft.fee
    if dropoff not in PLACES:
        dropoff = owner.dorm
        guessed.append("dropoff")
    if deadline is None:
        deadline = default_deadline(now)
        guessed.append("deadline")
    if not fee:
        fee = suggest_fee(draft.pickup, dropoff)
        guessed.append("fee")
    card = Card(
        item=draft.item, pickup=draft.pickup, dropoff=dropoff, deadline=deadline, fee=fee, note=draft.note
    )
    return card, guessed, parsed.provenance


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
    if any(place in meaning and place not in text for place in PLACES):
        return meaning, Provenance.rule("大模型说的话里地点和约定对不上，用了固定句式")
    return text, result.provenance
