"""豚豚对外的标准接口：A2A 1.0 的 JSON-RPC 绑定。

一只豚豚一个地址：``POST /a2a/{豚豚编号}/rpc``，请求体里的 ``method`` 说要做哪件事。
做的事和 HTTP+JSON 那一套完全一样（都在 ``a2a_service.py``），只是请求和错误换成 JSON-RPC 2.0 的写法：
出错时 HTTP 状态码仍是 200，错误放在 ``error`` 里（规范 9.5 节）；只有没带令牌回 401。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from order11 import a2a_service as service
from order11.a2a import SendMessageRequest, StreamResponse, TaskState, Wire
from order11.a2a_routes import SSE_HEADERS
from order11.a2a_service import A2AError, Call, ListQuery
from order11.runtime import Runtime, runtime

router = APIRouter(prefix="/a2a", tags=["A2A 标准接口（JSON-RPC）"])

Id = str | int | None


class _Params(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class _TaskRef(_Params):
    id: str = Field(min_length=1)
    history_length: int | None = Field(default=None, ge=0)


class _ListParams(_Params):
    context_id: str | None = None
    status: TaskState | None = None
    page_size: int = 50
    page_token: str = ""
    history_length: int | None = 0
    include_artifacts: bool = False
    status_timestamp_after: datetime | None = None


def _failure(
    id_: Id, code: int, message: str, data: list[dict[str, Any]] | None = None, status: int = 200
) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if data:
        error["data"] = data
    headers = {"WWW-Authenticate": 'Bearer realm="a2a"'} if status == 401 else None
    return JSONResponse({"jsonrpc": "2.0", "id": id_, "error": error}, status_code=status, headers=headers)


def _refusal(id_: Id, exc: A2AError) -> JSONResponse:
    """业务上的拒绝照 JSON-RPC 的习惯回 200；没带令牌是传输层的事，回 401，标准客户端才知道要去认证。"""
    return _failure(id_, exc.rpc_code, str(exc), [exc.info], status=401 if exc.status == 401 else 200)


def _parse[T: BaseModel](model: type[T], params: Any) -> T:
    try:
        return model.model_validate(params or {})
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise A2AError(400, "INVALID_ARGUMENT", f"参数不对：{where} {first['msg']}") from exc


# ── 每个方法：拿到参数，调同一套操作 ──────────────────────────────────


async def _send(call: Call, params: Any) -> Wire:
    return await service.send(call, _parse(SendMessageRequest, params))


async def _get(call: Call, params: Any) -> Wire:
    ref = _parse(_TaskRef, params)
    return service.get(call, ref.id, ref.history_length)


async def _list(call: Call, params: Any) -> Wire:
    query = _parse(_ListParams, params)
    return service.list_tasks(call, ListQuery(**query.model_dump()))


async def _cancel(call: Call, params: Any) -> Wire:
    return service.cancel(call, _parse(_TaskRef, params).id)


async def _push(call: Call, params: Any) -> Wire:
    raise service.push_not_supported()


async def _extended_card(call: Call, params: Any) -> Wire:
    raise service.no_extended_card()


async def _stream(call: Call, params: Any) -> AsyncIterator[StreamResponse | None]:
    return await service.stream(call, _parse(SendMessageRequest, params))


async def _subscribe(call: Call, params: Any) -> AsyncIterator[StreamResponse | None]:
    return await service.subscribe(call, _parse(_TaskRef, params).id)


_UNARY: dict[str, Callable[[Call, Any], Awaitable[Wire]]] = {
    "SendMessage": _send,
    "GetTask": _get,
    "ListTasks": _list,
    "CancelTask": _cancel,
    "CreateTaskPushNotificationConfig": _push,
    "GetTaskPushNotificationConfig": _push,
    "ListTaskPushNotificationConfigs": _push,
    "DeleteTaskPushNotificationConfig": _push,
    "GetExtendedAgentCard": _extended_card,
}
_STREAMING: dict[str, Callable[[Call, Any], Awaitable[AsyncIterator[StreamResponse | None]]]] = {
    "SendStreamingMessage": _stream,
    "SubscribeToTask": _subscribe,
}


async def _sse(request: Request, id_: Id, events: AsyncIterator[StreamResponse | None]) -> AsyncIterator[str]:
    async for event in events:
        if await request.is_disconnected():
            break
        if event is None:
            yield ": ping\n\n"
        else:
            reply = {"jsonrpc": "2.0", "id": id_, "result": event.wire()}
            yield f"data: {json.dumps(reply, ensure_ascii=False)}\n\n"


@router.post("/{tenant}/rpc/", include_in_schema=False, response_model=None)  # 有的客户端会多带一个斜杠
@router.post("/{tenant}/rpc", summary="JSON-RPC 入口：method 说要做哪件事", response_model=None)
async def rpc(
    tenant: str,
    request: Request,
    rt: Annotated[Runtime, Depends(runtime)],
    authorization: Annotated[str | None, Header()] = None,
    version: Annotated[str | None, Header(alias="A2A-Version")] = None,
    extensions: Annotated[str | None, Header(alias="A2A-Extensions")] = None,
) -> Response:
    try:
        body = json.loads(await request.body())
    except ValueError:
        return _failure(None, -32700, "Invalid JSON payload")
    id_ = body.get("id") if isinstance(body, dict) else None
    well_formed = (
        isinstance(body, dict)
        and body.get("jsonrpc") == "2.0"
        and isinstance(body.get("method"), str)
        and isinstance(id_, str | int | None)
        and not isinstance(id_, bool)
        and isinstance(body.get("params", {}), dict)
    )
    if not well_formed:
        return _failure(
            id_ if isinstance(id_, str | int) else None, -32600, "Request payload validation error"
        )
    if "id" not in body:
        # JSON-RPC 里不带 id 的请求是“通知”：规定不许回内容。这里的方法都要看结果才有意义，所以通知不执行
        return Response(status_code=204)
    method, params = body["method"], body.get("params")
    if method not in _UNARY and method not in _STREAMING:
        return _failure(id_, -32601, "Method not found")

    call = Call(rt, tenant, authorization, version, extensions)
    try:
        call.check_version()
        if method in _STREAMING:
            events = await _STREAMING[method](call, params)
            return StreamingResponse(
                _sse(request, id_, events), media_type="text/event-stream", headers=SSE_HEADERS
            )
        result = await _UNARY[method](call, params)
    except A2AError as exc:
        return _refusal(id_, exc)
    return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": result.wire()})
