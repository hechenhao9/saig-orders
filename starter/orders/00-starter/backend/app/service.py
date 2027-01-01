"""业务逻辑：不碰 HTTP，方便单独测试。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import prompts
from app.models import Status, Ticket
from app.schemas import TicketDraft
from saigkit.llm import LLM, TextStream, system, user


def create_ticket(session: Session, llm: LLM, text: str) -> Ticket:
    """大模型把原话整理成结构化工单，校验通过后入库。"""
    parsed = llm.structured([system(prompts.TRIAGE), user(text)], TicketDraft, purpose="整理工单")
    ticket = Ticket(raw_text=text, provenance=parsed.provenance.model_dump(), **parsed.value.model_dump())
    session.add(ticket)
    session.flush()
    return ticket


def list_tickets(session: Session) -> list[Ticket]:
    return list(session.scalars(select(Ticket).order_by(Ticket.id.desc())))


def set_status(ticket: Ticket, status: Status) -> Ticket:
    ticket.status = status
    return ticket


def answer(llm: LLM, ticket: Ticket, question: str) -> TextStream:
    """就一张工单流式回答问题；上下文只有这张工单，防止模型自由发挥。"""
    context = (
        f"标题：{ticket.title}\n类别：{ticket.category}\n紧急程度：{ticket.urgency}\n"
        f"概述：{ticket.summary}\n原话：{ticket.raw_text}\n建议步骤：{'；'.join(ticket.steps)}"
    )
    return llm.stream(
        [system(prompts.ANSWER.format(ticket=context)), user(question)],
        purpose="工单问答",
    )
