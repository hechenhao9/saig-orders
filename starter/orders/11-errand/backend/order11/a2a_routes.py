"""豚豚对外的标准接口：A2A 1.0 的 HTTP+JSON 绑定。

每只豚豚是一个 tenant：``/a2a/{豚豚编号}/message:send``、``/a2a/{豚豚编号}/tasks/{id}`` ……
路径、字段名、状态枚举、错误格式都照官方定义（a2a.proto），别人用标准客户端就能直接来请我们的豚豚帮忙。
本站的豚豚互相说话走的是同一个 ``Engine.receive``，没有另一条“内部通道”。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, select

from order11 import errand as ext
from order11 import mandate
from order11.a2a import (
    PROTOCOL_VERSION,
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    HTTPAuthSecurityScheme,
    ListTasksResponse,
    SecurityScheme,
    SendMessageRequest,
    SendMessageResponse,
    StreamResponse,
    TaskState,
    TaskStatusUpdateEvent,
)
from order11.engine import Engine, Refused
from order11.models import Student, TaskRow
from order11.runtime import Runtime, runtime

router = APIRouter(prefix="/a2a", tags=["A2A 标准接口"])
RuntimeDep = Annotated[Runtime, Depends(runtime)]

# A2A 规定的错误原因 → HTTP 状态码
_STATUS = {"TASK_NOT_FOUND": 404, "TASK_NOT_CANCELABLE": 409, "UNSUPPORTED_OPERATION": 400}
_GRPC = {400: "INVALID_ARGUMENT", 401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED", 404: "NOT_FOUND"}


class A2AError(Exception):
    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status, self.reason = status, reason

    def response(self) -> JSONResponse:
        """google.rpc.Status 的 JSON 写法，细节里带 A2A 要求的 ErrorInfo。"""
        return JSONResponse(
            status_code=self.status,
            content={
                "error": {
                    "code": self.status,
                    "status": _GRPC.get(self.status, "FAILED_PRECONDITION"),
                    "message": str(self),
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                            "reason": self.reason,
                            "domain": "a2a-protocol.org",
                        }
                    ],
                }
            },
        )


def _from(exc: Refused) -> A2AError:
    return A2AError(_STATUS.get(exc.reason, exc.status), exc.reason, str(exc))


def _version(a2a_version: Annotated[str | None, Header()] = None) -> None:
    if a2a_version not in (None, "", PROTOCOL_VERSION):
        raise A2AError(400, "VERSION_NOT_SUPPORTED", f"只支持 A2A {PROTOCOL_VERSION}，收到的是 {a2a_version}")


def _caller(engine: Engine, authorization: str | None) -> Student:
    """来的是谁：外部豚豚登记时拿到的令牌。"""
    token = (authorization or "").removeprefix("Bearer ").strip()
    caller = engine.session.scalar(select(Student).where(Student.token == token)) if token else None
    if caller is None:
        raise A2AError(
            401,
            "UNAUTHENTICATED",
            "需要令牌：先 POST /api/external/register 登记，再带 Authorization: Bearer <token>",
        )
    return caller


def _agent(engine: Engine, tenant: str) -> Student:
    agent = engine.session.get(Student, tenant)
    if agent is None or agent.external:
        raise A2AError(404, "NOT_FOUND", f"没有这只豚豚：{tenant}")
    return agent


def _task(engine: Engine, tenant: str, task_id: str, caller: Student) -> TaskRow:
    task = engine.session.get(TaskRow, task_id)
    if task is None or task.agent_id != tenant or task.client_id != caller.id:
        raise A2AError(404, "TASK_NOT_FOUND", "没有这个任务")  # 别人的任务也说“没有”，不透露它存在
    return task


def _card(agent: Student, base: str) -> AgentCard:
    accepts = "、".join(agent.accepts) or "暂不接单"
    return AgentCard(
        name=f"{agent.name}的豚豚",
        description=f"替{agent.name}（{agent.dorm}）接收和回应校园互助请求。可以帮的事：{accepts}。花钱和见面一律先问主人。",
        supported_interfaces=[AgentInterface(url=f"{base}/a2a", tenant=agent.id)],
        provider=AgentProvider(organization="豚豚校园互助（比赛作品，同学均为虚构）", url=base),
        version="1.0.0",
        documentation_url=ext.EXTENSION_URI,
        capabilities=AgentCapabilities(
            streaming=True,
            push_notifications=False,
            extensions=[
                AgentExtension(
                    uri=ext.EXTENSION_URI,
                    description="互助单扩展：任务卡、约定、主人授权书的结构化格式",
                    required=True,
                    params={
                        "maxFee": ext.MAX_FEE,
                        "ownerKey": agent.device_jwk or mandate.public_jwk(agent.custodial_key),
                        "ownerKeyCustody": "device" if agent.device_jwk else "custodial",
                    },
                )
            ],
        ),
        security_schemes={"bearer": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme())},
        security_requirements=[{"schemes": {"bearer": {"list": []}}}],
        skills=[
            AgentSkill(
                id="errand",
                name="校园互助",
                description="收到一张互助单（errand.offer）后，按主人的规则筛选，再问主人，回复接或不接。",
                tags=["带饭", "取快递", "代买"],
                examples=["帮忙从二食堂带一份黄焖鸡到东3舍，12:30 前，跑腿费 3 分"],
            )
        ],
    )


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


@router.get("/agents", summary="本站所有豚豚的名片（方便外部豚豚挑人）")
def directory(request: Request, rt: RuntimeDep) -> list[dict[str, Any]]:
    def read(engine: Engine) -> list[dict[str, Any]]:
        students = engine.session.scalars(
            select(Student).where(Student.external.is_(False)).order_by(Student.id)
        )
        return [_card(s, _base(request)).wire() for s in students]

    return rt.read(read)


@router.get("/{tenant}/.well-known/agent-card.json", summary="这只豚豚的名片（Agent Card）")
def agent_card(tenant: str, request: Request, rt: RuntimeDep) -> JSONResponse:
    try:
        card = rt.read(lambda e: _card(_agent(e, tenant), _base(request)))
    except A2AError as exc:
        return exc.response()
    return JSONResponse(card.wire(), headers={"Cache-Control": "max-age=60"})


@router.post("/{tenant}/message:send", summary="给这只豚豚发一条消息（开新任务或接着说）")
def send_message(
    tenant: str,
    body: SendMessageRequest,
    rt: RuntimeDep,
    authorization: Annotated[str | None, Header()] = None,
    _: None = Depends(_version),
) -> JSONResponse:
    def write(engine: Engine) -> str:
        return engine.receive(
            client=_caller(engine, authorization), agent=_agent(engine, tenant), message=body.message
        ).id

    try:
        task_id = rt.run(write)
        rt.phrase_task(task_id)  # 回给对方的话先润色定稿，它拿到的和之后查到的是同一句
        length = body.configuration.history_length if body.configuration else None
        task = rt.read(lambda e: e.task_view(e.task(task_id), length))
    except A2AError as exc:
        return exc.response()
    except Refused as exc:
        return _from(exc).response()
    return JSONResponse(SendMessageResponse(task=task).wire())


@router.get("/{tenant}/tasks/{task_id}", summary="查一个任务现在的状态和往来消息")
def get_task(
    tenant: str,
    task_id: str,
    rt: RuntimeDep,
    history_length: Annotated[int | None, Query(alias="historyLength", ge=0)] = None,
    authorization: Annotated[str | None, Header()] = None,
    _: None = Depends(_version),
) -> JSONResponse:
    try:
        task = rt.read(
            lambda e: e.task_view(_task(e, tenant, task_id, _caller(e, authorization)), history_length)
        )
    except A2AError as exc:
        return exc.response()
    return JSONResponse(task.wire())


@router.get("/{tenant}/tasks", summary="列出我发给这只豚豚的任务")
def list_tasks(
    tenant: str,
    rt: RuntimeDep,
    context_id: Annotated[str | None, Query(alias="contextId")] = None,
    status: TaskState | None = None,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 50,
    page_token: Annotated[str, Query(alias="pageToken")] = "",
    history_length: Annotated[int | None, Query(alias="historyLength", ge=0)] = 0,
    authorization: Annotated[str | None, Header()] = None,
    _: None = Depends(_version),
) -> JSONResponse:
    def read(engine: Engine) -> ListTasksResponse:
        caller = _caller(engine, authorization)
        _agent(engine, tenant)
        where = [TaskRow.agent_id == tenant, TaskRow.client_id == caller.id]
        if context_id:
            where.append(TaskRow.context_id == context_id)
        if status:
            where.append(TaskRow.state == status)
        offset = int(page_token) if page_token.isdigit() else 0
        total = engine.session.scalar(select(func.count()).select_from(TaskRow).where(*where)) or 0
        rows = engine.session.scalars(
            select(TaskRow).where(*where).order_by(TaskRow.updated_at.desc()).offset(offset).limit(page_size)
        )
        more = offset + page_size < total
        return ListTasksResponse(
            tasks=[engine.task_view(row, history_length) for row in rows],
            next_page_token=str(offset + page_size) if more else "",
            page_size=page_size,
            total_size=total,
        )

    try:
        return JSONResponse(rt.read(read).wire())
    except A2AError as exc:
        return exc.response()


@router.post("/{tenant}/tasks/{task_id}:cancel", summary="撤回一个还没成交的请求")
def cancel_task(
    tenant: str,
    task_id: str,
    rt: RuntimeDep,
    authorization: Annotated[str | None, Header()] = None,
    _: None = Depends(_version),
) -> JSONResponse:
    def write(engine: Engine) -> None:
        caller = _caller(engine, authorization)
        engine.cancel(client=caller, task=_task(engine, tenant, task_id, caller))

    try:
        rt.run(write)
        rt.phrase_task(task_id)
        task = rt.read(lambda e: e.task_view(e.task(task_id)))
    except A2AError as exc:
        return exc.response()
    except Refused as exc:
        return _from(exc).response()
    return JSONResponse(task.wire())


def _sse(event: StreamResponse) -> str:
    return f"data: {json.dumps(event.wire(), ensure_ascii=False)}\n\n"


async def _follow(request: Request, rt: Runtime, task_id: str) -> AsyncIterator[str]:
    """先推一次完整任务，之后每次状态变化推一条，任务结束就收尾。"""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str] = asyncio.Queue()
    entry = (loop, queue)
    topic = f"task:{task_id}"
    rt.bus.subscribe(topic, entry)
    try:
        task = await asyncio.to_thread(rt.read, lambda e: e.task_view(e.task(task_id)))
        yield _sse(StreamResponse(task=task))
        while not task.status.state.terminal and not await request.is_disconnected():
            try:
                await asyncio.wait_for(queue.get(), 15)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            await asyncio.to_thread(rt.phrase_task, task_id)
            task = await asyncio.to_thread(rt.read, lambda e: e.task_view(e.task(task_id), 0))
            yield _sse(
                StreamResponse(
                    status_update=TaskStatusUpdateEvent(
                        task_id=task.id, context_id=task.context_id, status=task.status
                    )
                )
            )
    finally:
        rt.bus.unsubscribe(topic, entry)


_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@router.post(
    "/{tenant}/message:stream",
    summary="发一条消息，并一直收这个任务后续的状态变化（SSE）",
    response_model=None,
)
async def stream_message(
    tenant: str,
    body: SendMessageRequest,
    request: Request,
    rt: RuntimeDep,
    authorization: Annotated[str | None, Header()] = None,
    _: None = Depends(_version),
) -> JSONResponse | StreamingResponse:
    def write(engine: Engine) -> str:
        return engine.receive(
            client=_caller(engine, authorization), agent=_agent(engine, tenant), message=body.message
        ).id

    try:
        task_id = await asyncio.to_thread(rt.run, write)
        await asyncio.to_thread(rt.phrase_task, task_id)
    except A2AError as exc:
        return exc.response()
    except Refused as exc:
        return _from(exc).response()
    return StreamingResponse(
        _follow(request, rt, task_id), media_type="text/event-stream", headers=_SSE_HEADERS
    )


@router.get(
    "/{tenant}/tasks/{task_id}:subscribe",
    summary="订阅一个任务的状态变化（SSE），断线后可以重新订阅",
    response_model=None,
)
async def subscribe(
    tenant: str,
    task_id: str,
    request: Request,
    rt: RuntimeDep,
    authorization: Annotated[str | None, Header()] = None,
    _: None = Depends(_version),
) -> JSONResponse | StreamingResponse:
    try:
        state = await asyncio.to_thread(
            rt.read, lambda e: _task(e, tenant, task_id, _caller(e, authorization)).state
        )
    except A2AError as exc:
        return exc.response()
    if TaskState(state).terminal:
        return A2AError(400, "UNSUPPORTED_OPERATION", "这个任务已经结束，没有后续可订阅").response()
    return StreamingResponse(
        _follow(request, rt, task_id), media_type="text/event-stream", headers=_SSE_HEADERS
    )
