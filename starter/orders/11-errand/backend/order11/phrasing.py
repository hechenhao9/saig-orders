"""后台润色：把固定句式按豚豚的性格说得像人。

只改“给人看的那句话”，不碰载荷，所以润色成不成都不影响任何约定。三条规矩：
- 对方填的文字不给大模型看。句子里它们的位置是记号（engine.ITEM、engine.WHO），润色完再把原文填回去；
- 一句话只润色一次：动手前先把“等着润色”的标记抢到手，抢不到说明别人在做或已经做完；
- 调大模型的几秒钟里不占着数据库。
"""

from __future__ import annotations

from sqlalchemy import update
from sqlalchemy.orm import Session

from order11 import agent
from order11.models import Ask, MessageRow
from saigkit.llm import LLM, Provenance


def _speak(llm: LLM | None, persona: str, meaning: str, purpose: str) -> tuple[str, Provenance]:
    if llm is None:
        return meaning, Provenance.rule("这一分钟润色的次数用完了，用了固定句式")
    return agent.speak(llm, persona, meaning, purpose=purpose)


def _fill(text: str, slots: dict[str, str]) -> str:
    for slot, value in slots.items():
        text = text.replace(slot, value)
    return text


def phrase(llm: LLM | None, session: Session, what: str, row_id: int) -> str | None:
    """润色一句话。返回要通知的互助单编号；没做（不存在、已经润色过）返回 None。

    ``llm`` 为 None 表示这一分钟的大模型额度用完了：这句话就用固定句式，并如实标注。
    """
    return _message(llm, session, row_id) if what == "message" else _ask(llm, session, row_id)


def _message(llm: LLM | None, session: Session, row_id: int) -> str | None:
    row = session.get(MessageRow, row_id)
    if row is None or not row.persona:
        return None
    persona, slots, meaning = row.persona, dict(row.slots), row.template or row.text
    taken = update(MessageRow).where(MessageRow.id == row_id, MessageRow.persona == persona)
    if getattr(session.execute(taken.values(persona="")), "rowcount", 0) != 1:
        session.rollback()
        return None
    session.commit()  # 标记先落库，再去调大模型：这几秒不占着数据库
    said, provenance = _speak(llm, persona, meaning, "豚豚说话")
    text = _fill(said, slots)
    row = session.get(MessageRow, row_id)
    if row is None:
        return None
    row.text, row.provenance = text, provenance.model_dump()
    parts = [{**part, "text": text} if "text" in part else part for part in row.wire["parts"]]
    row.wire = {**row.wire, "parts": parts}
    session.commit()
    return row.context_id


def _ask(llm: LLM | None, session: Session, row_id: int) -> str | None:
    row = session.get(Ask, row_id)
    if row is None or not row.persona:
        return None
    persona, slots, meaning = row.persona, dict(row.slots), row.template or row.prompt
    taken = update(Ask).where(Ask.id == row_id, Ask.persona == persona)
    if getattr(session.execute(taken.values(persona="")), "rowcount", 0) != 1:
        session.rollback()
        return None
    session.commit()
    said, provenance = _speak(llm, persona, meaning, "问主人")
    row = session.get(Ask, row_id)
    if row is None:
        return None
    row.prompt, row.provenance = _fill(said, slots), provenance.model_dump()
    session.commit()
    return row.errand_id
