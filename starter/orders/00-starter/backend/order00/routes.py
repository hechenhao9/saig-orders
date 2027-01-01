"""HTTP 接口：只做收参数、调业务、回结果。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse

from order00 import service
from order00.models import Ticket
from order00.schemas import AnswerOut, Question, TicketCreate, TicketOut, TicketUpdate
from saigkit import LLMDep, SessionDep, SessionFactoryDep
from saigkit.app import sse_response
from saigkit.llm import Provenance
from saigkit.uploads import read_photo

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


@router.post("/photo", status_code=201, summary="拍照建单：看图模型读照片，整理成结构化工单")
def create_from_photo(
    photo: UploadFile,
    session: SessionDep,
    llm: LLMDep,
    text: Annotated[str, Form(max_length=2000)] = "",
) -> TicketOut:
    ticket = service.create_ticket_from_photo(session, llm, read_photo(photo), text)
    return TicketOut.model_validate(ticket)


@router.get("", summary="工单列表（新的在前）")
def index(session: SessionDep) -> list[TicketOut]:
    return [TicketOut.model_validate(t) for t in service.list_tickets(session)]


@router.get("/{ticket_id}", summary="工单详情")
def show(ticket: TicketDep) -> TicketOut:
    return TicketOut.model_validate(ticket)


@router.get("/{ticket_id}/photo", summary="工单的现场照片")
def photo(ticket: TicketDep) -> Response:
    if ticket.photo is None:
        raise HTTPException(404, "这张工单没有照片")
    return Response(
        ticket.photo.data, media_type=ticket.photo.mime, headers={"Cache-Control": "private, max-age=86400"}
    )


@router.patch("/{ticket_id}", summary="更新处理状态")
def update(ticket: TicketDep, body: TicketUpdate) -> TicketOut:
    return TicketOut.model_validate(service.set_status(ticket, body.status))


@router.delete("/{ticket_id}", status_code=204, summary="删除工单（照片和问答一并删除）")
def delete(ticket: TicketDep, session: SessionDep) -> None:
    session.delete(ticket)


@router.get("/{ticket_id}/answers", summary="这张工单问过的问题和回答")
def answers(ticket: TicketDep) -> list[AnswerOut]:
    return [AnswerOut.model_validate(a) for a in ticket.answers]


@router.post("/{ticket_id}/ask", summary="就这张工单提问（流式回答，答完入库）")
def ask(ticket: TicketDep, body: Question, llm: LLMDep, sessions: SessionFactoryDep) -> StreamingResponse:
    ticket_id, question = ticket.id, body.text

    def save(text: str, provenance: Provenance) -> None:
        with sessions.begin() as session:  # 请求自己的会话这时已经关了，另开一个
            service.save_answer(session, ticket_id, question, text, provenance)

    return sse_response(service.answer(llm, ticket, question), on_done=save)
