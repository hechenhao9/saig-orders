"""业务逻辑：不碰 HTTP，方便单独测试。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from order00 import prompts
from order00.models import Answer, Photo, Status, Ticket
from order00.schemas import TicketDraft
from saigkit import uploads
from saigkit.llm import LLM, Parsed, Provenance, TextStream, system, user

NO_TEXT = "（只发了照片，没有说话）"


def create_ticket(session: Session, llm: LLM, text: str) -> Ticket:
    """大模型把原话整理成结构化工单，校验通过后入库。"""
    parsed = llm.structured([system(prompts.TRIAGE), user(text)], TicketDraft, purpose="整理工单")
    return _save(session, text, parsed)


def create_ticket_from_photo(session: Session, llm: LLM, photo: uploads.Photo, text: str) -> Ticket:
    """看图建单：照片交给看图模型，和文字建单产出同一种结构。"""
    said = text.strip() or NO_TEXT
    parsed = llm.structured(
        [system(prompts.TRIAGE_PHOTO), user(f"住户说：{said}", photo.for_llm())],
        TicketDraft,
        purpose="看图整理工单",
        role="vision",
    )
    ticket = _save(session, said, parsed)
    ticket.photo = Photo(mime=photo.mime, data=photo.data)
    session.flush()
    return ticket


def _save(session: Session, raw_text: str, parsed: Parsed[TicketDraft]) -> Ticket:
    ticket = Ticket(raw_text=raw_text, provenance=parsed.provenance.model_dump(), **parsed.value.model_dump())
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
        [system(prompts.ANSWER), user(f"工单：\n{context}\n\n问题：{question}")],
        purpose="工单问答",
    )


def save_answer(session: Session, ticket_id: int, question: str, text: str, provenance: Provenance) -> None:
    """回答完整答完后才存；中途断掉的半句话不入库。工单在回答期间被删了就不存。"""
    if session.get(Ticket, ticket_id) is not None:
        session.add(
            Answer(ticket_id=ticket_id, question=question, text=text, provenance=provenance.model_dump())
        )
