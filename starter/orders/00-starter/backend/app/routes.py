"""HTTP 接口：只做收参数、调业务、回结果。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app import service
from app.models import Ticket
from app.schemas import Question, TicketCreate, TicketOut, TicketUpdate
from saigkit import LLMDep, SessionDep
from saigkit.app import sse_response

router = APIRouter(prefix="/api/tickets", tags=["工单"])


def get_ticket(ticket_id: int, session: SessionDep) -> Ticket:
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(404, "没有这张工单")
    return ticket


TicketDep = Annotated[Ticket, Depends(get_ticket)]


@router.post("", status_code=201, summary="一句话建单：大模型整理成结构化工单")
def create(body: TicketCreate, session: SessionDep, llm: LLMDep) -> TicketOut:
    return TicketOut.model_validate(service.create_ticket(session, llm, body.text))


@router.get("", summary="工单列表（新的在前）")
def index(session: SessionDep) -> list[TicketOut]:
    return [TicketOut.model_validate(t) for t in service.list_tickets(session)]


@router.get("/{ticket_id}", summary="工单详情")
def show(ticket: TicketDep) -> TicketOut:
    return TicketOut.model_validate(ticket)


@router.patch("/{ticket_id}", summary="更新处理状态")
def update(ticket: TicketDep, body: TicketUpdate) -> TicketOut:
    return TicketOut.model_validate(service.set_status(ticket, body.status))


@router.post("/{ticket_id}/ask", summary="就这张工单提问（流式回答）")
def ask(ticket: TicketDep, body: Question, llm: LLMDep) -> StreamingResponse:
    return sse_response(service.answer(llm, ticket, body.text))
