"""豚豚对外能做的几件事（A2A 1.0 的几个操作），不管对方用哪种写法来调。

两种写法（协议叫“绑定”）共用这里的实现：``a2a_routes.py`` 是 HTTP+JSON，``a2a_jsonrpc.py`` 是 JSON-RPC。
本站的豚豚互相说话走的是同一个 ``Engine.receive``，没有另一条“内部通道”。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from order11 import conformance, mandate
from order11 import errand as ext
from order11.a2a import (
    JSON,
    PROTOCOL_VERSION,
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    Artifact,
    HTTPAuthSecurityScheme,
    ListTasksResponse,
    Message,
    SecurityScheme,
    SendMessageConfiguration,
    SendMessageRequest,
    SendMessageResponse,
    StreamResponse,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)
from order11.engine import Engine, Platform, Refused
from order11.models import Student, TaskRow
from order11.runtime import Runtime

A2A_JSON = "application/a2a+json"  # A2A 1.0.1 规定的内容类型
ACCEPTED_MEDIA = {JSON, A2A_JSON}  # 消息里的内容除了各种文字，只收这两种

# A2A 规定的错误（规范 5.4 节）：原因 →（HTTP 状态码，JSON-RPC 错误码，google.rpc 状态名）
A2A_ERRORS: dict[str, tuple[int, int, str]] = {
    "TASK_NOT_FOUND": (404, -32001, "NOT_FOUND"),
    "TASK_NOT_CANCELABLE": (400, -32002, "FAILED_PRECONDITION"),
    "PUSH_NOTIFICATION_NOT_SUPPORTED": (400, -32003, "FAILED_PRECONDITION"),
    "UNSUPPORTED_OPERATION": (400, -32004, "FAILED_PRECONDITION"),
    "CONTENT_TYPE_NOT_SUPPORTED": (400, -32005, "INVALID_ARGUMENT"),
    "EXTENDED_AGENT_CARD_NOT_CONFIGURED": (400, -32007, "FAILED_PRECONDITION"),
    "EXTENSION_SUPPORT_REQUIRED": (400, -32008, "FAILED_PRECONDITION"),
    "VERSION_NOT_SUPPORTED": (400, -32009, "FAILED_PRECONDITION"),
}
# 其余错误按 HTTP 状态码归类：状态码 →（google.rpc 状态名，JSON-RPC 错误码）。
# JSON-RPC 这边：格式问题用它自己的 -32602；其余是“请求没毛病、但这一步不让做”，用应用自己的号段
# （-31xxx，和 HTTP 状态码对得上），不用 -32603，免得对方以为是服务器坏了去重试。
_BY_STATUS = {
    400: ("INVALID_ARGUMENT", -32602),
    401: ("UNAUTHENTICATED", -31401),
    403: ("PERMISSION_DENIED", -31403),
    404: ("NOT_FOUND", -31404),
    409: ("FAILED_PRECONDITION", -31409),
    411: ("INVALID_ARGUMENT", -32602),
    413: ("INVALID_ARGUMENT", -32602),
    422: ("INVALID_ARGUMENT", -32602),
    429: ("RESOURCE_EXHAUSTED", -31429),
}
A2A_DOMAIN = "a2a-protocol.org"
# 任务到了这些状态，就轮到发起方了：等结果的请求可以返回
_SETTLED = {TaskState.input_required, TaskState.auth_required}


class A2AError(Exception):
    """一次调用被拒绝。两种绑定各自把它写成自己的错误格式。"""

    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        grpc, rpc_code = _BY_STATUS.get(status, ("INTERNAL", -32603))
        self.status, self.rpc_code, self.grpc = A2A_ERRORS.get(reason, (status, rpc_code, grpc))

    @property
    def info(self) -> dict[str, str]:
        """A2A 要求每个错误都带的 ErrorInfo：同一个状态码下靠 reason 区分是哪种错。"""
        return {
            "@type": "type.googleapis.com/google.rpc.ErrorInfo",
            "reason": self.reason,
            # A2A 规定的九种错误用 A2A 的域；互助单扩展自己的（授权书无效、约定对不上等）用扩展的域
            "domain": A2A_DOMAIN if self.reason in A2A_ERRORS else ext.ERROR_DOMAIN,
        }


def refused(exc: Refused) -> A2AError:
    return A2AError(exc.status, exc.reason, str(exc))


@dataclass(frozen=True)
class Call:
    """一次调用的来龙去脉：找哪只豚豚、带的什么令牌、声明的协议版本。"""

    rt: Runtime
    tenant: str
    authorization: str | None
    version: str | None
    extensions: str | None = None  # A2A-Extensions 请求头：来访者声明自己支持哪些扩展

    def check_version(self) -> None:
        """只认 A2A 1.0。规范 3.6 节：只比主版本和次版本；不带版本的请求要当成 0.3，而 0.3 这里不支持。"""
        asked = (self.version or "").strip()
        if ".".join(asked.split(".")[:2]) != PROTOCOL_VERSION:
            raise A2AError(
                400,
                "VERSION_NOT_SUPPORTED",
                f"只支持 A2A {PROTOCOL_VERSION}，请带上 A2A-Version: {PROTOCOL_VERSION}"
                f"（收到的是 {asked or '空，按规范算 0.3'}）",
            )

    @property
    def self_check(self) -> bool:
        return is_self_check(self.tenant)

    def caller(self, engine: Engine) -> Student:
        """来的是谁：外部豚豚登记时拿到的令牌。协议自检豚豚不设门槛，来的人都算同一位匿名来访者。"""
        if self.self_check:
            return engine.student(conformance.CLIENT)
        token = (self.authorization or "").removeprefix("Bearer ").strip()
        digest = hashlib.sha256(token.encode()).hexdigest()
        caller = engine.session.scalar(select(Student).where(Student.token_hash == digest)) if token else None
        if caller is None:
            raise A2AError(
                401,
                "UNAUTHENTICATED",
                "需要令牌：先 POST /api/external/register 登记，再带 Authorization: Bearer <token>",
            )
        return caller

    def task(self, engine: Engine, task_id: str) -> TaskRow:
        caller = self.caller(engine)
        task = engine.session.get(TaskRow, task_id)
        if task is None or task.agent_id != self.tenant or task.client_id != caller.id:
            raise A2AError(404, "TASK_NOT_FOUND", "没有这个任务")  # 别人的任务也说“没有”，不透露它存在
        return task


def is_self_check(tenant: str) -> bool:
    return tenant == conformance.AGENT and conformance.enabled()


def agent(engine: Engine, tenant: str) -> Student:
    found = engine.session.get(Student, tenant)
    if found is None or (found.external and not is_self_check(tenant)):
        raise A2AError(404, "NOT_FOUND", f"没有这只豚豚：{tenant}")
    return found


def _interfaces(base: str, tenant: str) -> list[AgentInterface]:
    """同一只豚豚的两种调法。排在前面的是首选。"""
    return [
        AgentInterface(url=f"{base}/a2a/{tenant}", protocol_binding="HTTP+JSON"),
        AgentInterface(url=f"{base}/a2a/{tenant}/rpc", protocol_binding="JSONRPC"),
    ]


def _self_check_card(base: str) -> AgentCard:
    return AgentCard(
        name="协议自检豚豚",
        description="只用来跑 A2A 官方一致性测试（a2a-tck）：照官方剧本回话，不参加互助。",
        supported_interfaces=_interfaces(base, conformance.AGENT),
        provider=AgentProvider(organization="豚豚校园互助（比赛作品，同学均为虚构）", url=base),
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        default_input_modes=["text/plain", JSON],
        default_output_modes=["text/plain", JSON],
        skills=[
            AgentSkill(
                id="conformance",
                name="协议自检",
                description="按 messageId 的前缀执行官方测试剧本。",
                tags=["conformance"],
            )
        ],
    )


CARD_TTL_SECONDS = 24 * 3600  # 一张名片签出来管多久。过期的名片不该再信：主人可能已经换了钥匙


def card(agent: Student, base: str, platform: Platform, now: datetime) -> AgentCard:
    """一只豚豚的名片。平台用自己的钥匙给它签了名（规范 8.4 节）：名片里写着主人的公钥，
    验证授权书的人对的就是这里的钥匙，而平台的公钥在 ``/.well-known/jwks.json``。

    ``base`` 是本站对外的地址，来自服务器自己的配置，不是来访者请求头里写的（见 Runtime.public_base）：
    名片上的接口地址是被签名的内容，谁都能改的话，平台就成了给任意地址盖章的机器。
    签名头里带签发时间 ``iat`` 和到期时间 ``exp``（一天）。
    """
    if agent.id == conformance.AGENT:
        return _self_check_card(base)
    accepts = "、".join(agent.accepts) or "暂不接单"
    owner: dict[str, Any] = {"maxFee": ext.MAX_FEE, "ownerId": agent.id}
    if agent.device_jwk:
        owner |= {"ownerKey": agent.device_jwk, "ownerKeyId": mandate.key_id(agent.device_jwk)}
    else:  # 没有本机钥匙：真人的同意由平台见证，没人认领的由模拟主人回答，都用平台的钥匙如实标注
        owner |= {"witnessedBy": platform.kid, "simulated": agent.claim_hash is None}
    unsigned = AgentCard(
        name=f"{agent.name}的豚豚",
        description=f"替{agent.name}（{agent.dorm}）接收和回应校园互助请求。可以帮的事：{accepts}。花钱和见面一律先问主人。",
        supported_interfaces=_interfaces(base, agent.id),
        provider=AgentProvider(organization="豚豚校园互助（比赛作品，同学均为虚构）", url=base),
        version="1.0.0",
        documentation_url=f"{base}/protocol/errand/v1",
        capabilities=AgentCapabilities(
            streaming=True,
            push_notifications=False,
            extensions=[
                AgentExtension(
                    uri=ext.EXTENSION_URI,
                    description="互助单扩展：任务卡、约定、主人授权书的结构化格式",
                    required=True,
                    params=owner,
                )
            ],
        ),
        security_schemes={"bearer": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme())},
        security_requirements=[{"schemes": {"bearer": {}}}],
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
    issued = int(now.timestamp())
    signature = mandate.jws_sign(
        platform.pem,
        mandate.without_empty(unsigned.wire()),  # 规范 8.4.1：空值不参加签名
        kid=platform.kid,
        header={"iat": issued, "exp": issued + CARD_TTL_SECONDS},
    )
    return unsigned.model_copy(update={"signatures": [signature]})


# ── 操作 ──────────────────────────────────────────────────────────────


def _check_media(message: Message) -> None:
    """文件类的内容只收文字和 JSON；别的类型明说不支持，不装作收下了。"""
    for part in message.parts:
        kind = (part.media_type or "").split(";")[0].strip().lower()
        if kind and kind not in ACCEPTED_MEDIA and not kind.startswith("text/"):
            raise A2AError(400, "CONTENT_TYPE_NOT_SUPPORTED", f"不支持的内容类型：{kind}")


def _accept(call: Call, body: SendMessageRequest) -> str | Message:
    """收下一条消息。返回任务编号；协议自检豚豚按剧本可能直接回一句话。"""

    def write(engine: Engine) -> str | Message:
        client, helper = call.caller(engine), agent(engine, call.tenant)
        _check_media(body.message)
        if call.self_check:
            result = conformance.receive(engine, client, helper, body.message)
            return result if isinstance(result, Message) else result.id
        declared = {uri.strip() for uri in (call.extensions or "").split(",")} | set(
            body.message.extensions or []
        )
        if ext.EXTENSION_URI not in declared:  # 名片上写了这个扩展是必需的（规范 3.3.4 节）
            raise A2AError(
                400,
                "EXTENSION_SUPPORT_REQUIRED",
                f"和豚豚说话要用互助单扩展：请带上请求头 A2A-Extensions: {ext.EXTENSION_URI}",
            )
        return engine.receive(client=client, agent=helper, message=body.message).id

    try:
        return call.rt.run(write)
    except Refused as exc:
        raise refused(exc) from exc


async def _settled(rt: Runtime, task_id: str, limit: float) -> None:
    """等到任务结束，或者轮到发起方说话（规范 3.2.2 节“阻塞”的含义）。最多等 ``limit`` 秒。"""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str] = asyncio.Queue()
    entry, topic = (loop, queue), f"task:{task_id}"
    rt.bus.subscribe(topic, entry)
    try:
        deadline = loop.time() + limit
        while True:
            state = TaskState(await asyncio.to_thread(rt.read, lambda e: e.task(task_id).state))
            if state.terminal or state in _SETTLED or loop.time() >= deadline:
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(queue.get(), max(0.05, min(5, deadline - loop.time())))
    finally:
        rt.bus.unsubscribe(topic, entry)


async def send(call: Call, body: SendMessageRequest) -> SendMessageResponse:
    """发一条消息：开新任务，或者接着一个任务说。"""
    rt = call.rt
    config = body.configuration or SendMessageConfiguration()
    accepted = await asyncio.to_thread(_accept, call, body)
    if isinstance(accepted, Message):
        return SendMessageResponse(message=accepted)
    if not config.return_immediately:
        await _settled(rt, accepted, rt.settle_limit)
    task = await asyncio.to_thread(rt.read, lambda e: e.task_view(e.task(accepted), config.history_length))
    return SendMessageResponse(task=task)


def get(call: Call, task_id: str, history_length: int | None) -> Task:
    return call.rt.read(lambda e: e.task_view(call.task(e, task_id), history_length))


@dataclass(frozen=True)
class ListQuery:
    context_id: str | None = None
    status: TaskState | None = None
    page_size: int = 50
    page_token: str = ""
    history_length: int | None = 0
    include_artifacts: bool = False
    status_timestamp_after: datetime | None = None


def list_tasks(call: Call, query: ListQuery) -> ListTasksResponse:
    """列出来访者发给这只豚豚的任务：最近有动静的排前面，按页给。"""
    if not 1 <= query.page_size <= 100:
        raise A2AError(400, "INVALID_ARGUMENT", "pageSize 要在 1 到 100 之间")
    if query.history_length is not None and query.history_length < 0:
        raise A2AError(400, "INVALID_ARGUMENT", "historyLength 不能是负数")
    if query.page_token and not query.page_token.isdigit():
        raise A2AError(400, "INVALID_ARGUMENT", "pageToken 不对：请原样用上一页返回的 nextPageToken")

    def read(engine: Engine) -> ListTasksResponse:
        caller = call.caller(engine)
        agent(engine, call.tenant)
        where = [TaskRow.agent_id == call.tenant, TaskRow.client_id == caller.id]
        if query.context_id:
            where.append(TaskRow.context_id == query.context_id)
        if query.status:
            where.append(TaskRow.state == query.status)
        if query.status_timestamp_after:
            where.append(TaskRow.updated_at > query.status_timestamp_after)
        offset = int(query.page_token or 0)
        total = engine.session.scalar(select(func.count()).select_from(TaskRow).where(*where)) or 0
        newest_first = (TaskRow.updated_at.desc(), TaskRow.id)
        rows = engine.session.scalars(
            select(TaskRow).where(*where).order_by(*newest_first).offset(offset).limit(query.page_size)
        )
        tasks = [engine.task_view(row, query.history_length) for row in rows]
        if not query.include_artifacts:
            tasks = [task.model_copy(update={"artifacts": None}) for task in tasks]
        more = offset + query.page_size < total
        return ListTasksResponse(
            tasks=tasks,
            next_page_token=str(offset + query.page_size) if more else "",
            page_size=query.page_size,
            total_size=total,
        )

    return call.rt.read(read)


def cancel(call: Call, task_id: str) -> Task:
    """撤回一个还没成交的请求。"""
    rt = call.rt

    def write(engine: Engine) -> None:
        task = call.task(engine, task_id)
        if call.self_check:
            conformance.cancel(engine, task)
        else:
            engine.cancel(client=call.caller(engine), task=task)

    try:
        rt.run(write)
    except Refused as exc:
        raise refused(exc) from exc
    return rt.read(lambda e: e.task_view(e.task(task_id)))


async def follow(rt: Runtime, task_id: str) -> AsyncIterator[StreamResponse | None]:
    """先给一次完整任务，之后状态每变一次、产出物每多一块各给一条，任务结束就收尾。

    十几秒没动静时给一个 ``None``：调用方借这个机会发个心跳、看看对方是不是已经走了。
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str] = asyncio.Queue()
    entry = (loop, queue)
    topic = f"task:{task_id}"
    rt.bus.subscribe(topic, entry)  # 先订阅再读快照：两步之间发生的变化不会漏
    try:
        task = await asyncio.to_thread(rt.read, lambda e: e.task_view(e.task(task_id)))
        yield StreamResponse(task=task)
        state = task.status.state
        while not state.terminal:
            try:
                notice = json.loads(await asyncio.wait_for(queue.get(), 15))
            except TimeoutError:
                yield None
                continue
            if notice.get("type") == "artifact":
                yield StreamResponse(
                    artifact_update=TaskArtifactUpdateEvent(
                        task_id=task.id,
                        context_id=task.context_id,
                        artifact=Artifact.model_validate(notice["artifact"]),
                        append=notice["append"],
                        last_chunk=notice["lastChunk"],
                    )
                )
                continue
            now = (await asyncio.to_thread(rt.read, lambda e: e.task_view(e.task(task_id), 0))).status
            # 通知里记着当时的状态：读到的已经是更后面的状态时，这一条按当时的状态给，顺序不乱
            state = TaskState(notice.get("state", now.state))
            status = now if state == now.state else TaskStatus(state=state, timestamp=now.timestamp)
            yield StreamResponse(
                status_update=TaskStatusUpdateEvent(
                    task_id=task.id, context_id=task.context_id, status=status
                )
            )
    finally:
        rt.bus.unsubscribe(topic, entry)


async def _once(message: Message) -> AsyncIterator[StreamResponse | None]:
    yield StreamResponse(message=message)


async def stream(call: Call, body: SendMessageRequest) -> AsyncIterator[StreamResponse | None]:
    """发一条消息，并一直收这个任务后续的变化。出错在返回之前就抛，不会流到一半才报。"""
    accepted = await asyncio.to_thread(_accept, call, body)
    if isinstance(accepted, Message):  # 一问一答，没有任务可跟：给这一条就结束
        return _once(accepted)
    return follow(call.rt, accepted)


async def subscribe(call: Call, task_id: str) -> AsyncIterator[StreamResponse | None]:
    """订阅一个还没结束的任务；断线后可以再订阅。"""
    state = await asyncio.to_thread(call.rt.read, lambda e: call.task(e, task_id).state)
    if TaskState(state).terminal:
        raise A2AError(400, "UNSUPPORTED_OPERATION", "这个任务已经结束，没有后续可订阅")
    return follow(call.rt, task_id)


def push_not_supported() -> A2AError:
    return A2AError(400, "PUSH_NOTIFICATION_NOT_SUPPORTED", "豚豚不支持推送通知：请用流式发送或者订阅任务")


def no_extended_card() -> A2AError:
    return A2AError(400, "UNSUPPORTED_OPERATION", "豚豚没有扩展名片，公开名片就是全部")
