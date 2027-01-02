"""豚豚对外的标准接口：A2A 1.0 的 HTTP+JSON 绑定。

每只豚豚有自己的一组地址：``/a2a/{豚豚编号}/message:send``、``/a2a/{豚豚编号}/tasks/{id}`` ……
路径、字段名、状态枚举、错误格式都照官方定义，别人用标准客户端就能直接来请我们的豚豚帮忙。
每个操作具体做什么在 ``a2a_service.py``，这里只管 HTTP 这一层的写法。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import select

from order11 import a2a_service as service
from order11.a2a import SendMessageRequest, StreamResponse, TaskState
from order11.a2a_service import A2A_JSON, A2AError, Call, ListQuery
from order11.engine import Engine
from order11.models import Student
from order11.runtime import NoPublicUrl, Runtime, runtime

router = APIRouter(prefix="/a2a", tags=["A2A 标准接口（HTTP+JSON）"])
RuntimeDep = Annotated[Runtime, Depends(runtime)]

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class A2AResponse(JSONResponse):
    media_type = A2A_JSON


def error_response(exc: A2AError) -> JSONResponse:
    """AIP-193 的错误写法（规范 11.6 节）：google.rpc.Status 包在 error 里，细节带 ErrorInfo。"""
    body = {"code": exc.status, "status": exc.grpc, "message": str(exc), "details": [exc.info]}
    headers = {"WWW-Authenticate": 'Bearer realm="a2a"'} if exc.status == 401 else None
    return A2AResponse(status_code=exc.status, content={"error": body}, headers=headers)


def call(
    tenant: str,
    rt: RuntimeDep,
    authorization: Annotated[str | None, Header()] = None,
    version: Annotated[str | None, Header(alias="A2A-Version")] = None,
    version_in_query: Annotated[str | None, Query(alias="A2A-Version")] = None,
    extensions: Annotated[str | None, Header(alias="A2A-Extensions")] = None,
) -> Call:
    """每个请求先过这一关：认出找的是谁、带的什么令牌，并核对协议版本（请求头或查询参数都行）。"""
    made = Call(rt, tenant, authorization, version or version_in_query, extensions)
    made.check_version()
    return made


CallDep = Annotated[Call, Depends(call)]


def base_url(request: Request, rt: Runtime) -> str:
    """本站对外的地址（名片上签名的就是它）。来访者用了一个服务器不认的 Host：不签，明说原因。"""
    try:
        return rt.public_base(request)
    except NoPublicUrl as exc:
        raise A2AError(
            400,
            "FAILED_PRECONDITION",
            f"这台服务器没有配置对外地址，不给 Host 为 {exc} 的请求签发名片（部署时设置 ERRAND_PUBLIC_URL）",
        ) from exc


@router.get("/agents", summary="本站所有豚豚的名片（方便外部豚豚挑人）")
def directory(request: Request, rt: RuntimeDep) -> list[dict[str, Any]]:
    base = base_url(request, rt)

    def read(engine: Engine) -> list[dict[str, Any]]:
        students = engine.session.scalars(
            select(Student).where(Student.external.is_(False)).order_by(Student.id)
        )
        return [service.card(s, base, rt.platform, engine.real_clock()).wire() for s in students]

    return rt.read(read)


@router.get("/{tenant}/.well-known/agent-card.json", summary="这只豚豚的名片（Agent Card）")
def agent_card(
    tenant: str,
    request: Request,
    rt: RuntimeDep,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    base = base_url(request, rt)
    card = rt.read(lambda e: service.card(service.agent(e, tenant), base, rt.platform, e.real_clock())).wire()
    # 名片内容的指纹当 ETag：内容没变，再来问只回 304，不重发（规范 8.6 节）
    content = {key: value for key, value in card.items() if key != "signatures"}  # 签名每次不同，不算内容
    etag = f'"{hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:32]}"'
    headers = {"Cache-Control": "public, max-age=60", "ETag": etag}
    if if_none_match and etag in {tag.strip() for tag in if_none_match.split(",")}:
        return Response(status_code=304, headers=headers)
    return A2AResponse(card, headers=headers)


@router.post(
    "/{tenant}/message:send", summary="给这只豚豚发一条消息（开新任务或接着说）", response_model=None
)
async def send_message(body: SendMessageRequest, made: CallDep) -> JSONResponse:
    return A2AResponse((await service.send(made, body)).wire())


@router.get("/{tenant}/tasks/{task_id}", summary="查一个任务现在的状态和往来消息")
def get_task(
    task_id: str,
    made: CallDep,
    history_length: Annotated[int | None, Query(alias="historyLength", ge=0)] = None,
) -> JSONResponse:
    return A2AResponse(service.get(made, task_id, history_length).wire())


@router.get("/{tenant}/tasks", summary="列出我发给这只豚豚的任务")
def list_tasks(
    made: CallDep,
    context_id: Annotated[str | None, Query(alias="contextId")] = None,
    status: TaskState | None = None,
    page_size: Annotated[int, Query(alias="pageSize")] = 50,
    page_token: Annotated[str, Query(alias="pageToken")] = "",
    history_length: Annotated[int | None, Query(alias="historyLength")] = 0,
    include_artifacts: Annotated[bool, Query(alias="includeArtifacts")] = False,
    changed_after: Annotated[datetime | None, Query(alias="statusTimestampAfter")] = None,
) -> JSONResponse:
    if changed_after is not None and changed_after.tzinfo is None:
        raise A2AError(400, "INVALID_ARGUMENT", "statusTimestampAfter 要带时区，例如 2027-01-02T04:00:00Z")
    query = ListQuery(
        context_id, status, page_size, page_token, history_length, include_artifacts, changed_after
    )
    return A2AResponse(service.list_tasks(made, query).wire())


@router.post("/{tenant}/tasks/{task_id}:cancel", summary="撤回一个还没成交的请求")
def cancel_task(task_id: str, made: CallDep) -> JSONResponse:
    return A2AResponse(service.cancel(made, task_id).wire())


async def sse(request: Request, events: AsyncIterator[StreamResponse | None]) -> AsyncIterator[str]:
    """把事件写成 SSE；没动静时发一行注释当心跳，对方走了就停。"""
    async for event in events:
        if await request.is_disconnected():
            break
        yield ": ping\n\n" if event is None else f"data: {json.dumps(event.wire(), ensure_ascii=False)}\n\n"


@router.post(
    "/{tenant}/message:stream",
    summary="发一条消息，并一直收这个任务后续的状态变化（SSE）",
    response_model=None,
)
async def stream_message(body: SendMessageRequest, request: Request, made: CallDep) -> StreamingResponse:
    events = await service.stream(made, body)
    return StreamingResponse(sse(request, events), media_type="text/event-stream", headers=SSE_HEADERS)


@router.api_route(
    "/{tenant}/tasks/{task_id}:subscribe",
    methods=["POST", "GET"],  # 规范 1.0.1 用 POST；早先的写法是 GET，两种都收
    summary="订阅一个任务的状态变化（SSE），断线后可以重新订阅",
    response_model=None,
)
async def subscribe(task_id: str, request: Request, made: CallDep) -> StreamingResponse:
    events = await service.subscribe(made, task_id)
    return StreamingResponse(sse(request, events), media_type="text/event-stream", headers=SSE_HEADERS)


# ── 声明了不支持的两项能力：明确回规范规定的错误，不让对方猜 ─────────────────

_PUSH = "/{tenant}/tasks/{task_id}/pushNotificationConfigs"


@router.api_route(_PUSH, methods=["POST", "GET"], summary="推送通知（不支持）", response_model=None)
@router.api_route(
    _PUSH + "/{config_id}", methods=["GET", "DELETE"], include_in_schema=False, response_model=None
)
def push_not_supported(made: CallDep) -> None:
    raise service.push_not_supported()


@router.get("/{tenant}/extendedAgentCard", summary="登录后的扩展名片（不支持）", response_model=None)
def extended_card(made: CallDep) -> None:
    raise service.no_extended_card()
