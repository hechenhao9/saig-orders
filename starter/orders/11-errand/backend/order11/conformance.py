"""协议自检豚豚：给 A2A 官方一致性测试套件（a2a-tck）用的一只不办事的豚豚。

官方套件靠 messageId 的前缀告诉被测的豚豚“这一次请这样回”（见套件的 scenarios/*.feature），
所以要有一只照着剧本回话的豚豚。它只在设了 ``ERRAND_CONFORMANCE=1`` 时存在，不参加互助、没有积分往来。

它和办互助的豚豚走的是同一套接口代码（a2a_routes.py）、同一套报文定义（a2a.py）、同一张任务表，
所以官方套件在它身上验过的东西：路径、字段、错误格式、流式事件、分页，对每一只豚豚都成立。
"""

from __future__ import annotations

import base64
import os
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from order11.a2a import Artifact, Message, Part, Role, TaskState
from order11.engine import Engine, Refused
from order11.models import Student, TaskRow

AGENT = "tck"
CLIENT = "tck-client"  # 官方套件不带令牌，来的人都算这一位
STEP = 0.15  # 流式剧本里两步之间隔多久（秒）


def enabled() -> bool:
    return os.environ.get("ERRAND_CONFORMANCE") == "1"


def seed(session: Session) -> None:
    """自检开着时，补上这只豚豚和它的匿名来访者。"""
    if not enabled() or session.get(Student, AGENT) is not None:
        return
    for id_, name in ((AGENT, "协议自检"), (CLIENT, "协议自检的来访者")):
        session.add(
            Student(
                id=id_,
                name=name,
                dorm="",
                persona="",
                bio="只用来跑 A2A 官方一致性测试，不参加互助",
                free_hours=[],
                min_fee=0,
                max_walk=0,
                accepts=[],
                external=True,
                trusted_text=True,
            )
        )


def _says(text: str, task: TaskRow) -> Message:
    return Message(
        message_id=str(uuid.uuid4()),
        role=Role.agent,
        parts=[Part(text=text)],
        context_id=task.context_id,
        task_id=task.id,
    )


def _artifact(*parts: Part, id_: str | None = None) -> Artifact:
    return Artifact(artifact_id=id_ or str(uuid.uuid4()), name="output", parts=list(parts))


_FILE = Part(raw=base64.b64encode(b"tck").decode(), media_type="text/plain", filename="output.txt")
_FILE_URL = Part(url="https://example.com/output.txt", media_type="text/plain", filename="output.txt")

# 一问就答完的剧本：messageId 前缀 → 任务带上的产出物（长的前缀排前面，先匹配到）
_ARTIFACTS: dict[str, Callable[[], Artifact] | None] = {
    "tck-artifact-file-url": lambda: _artifact(_FILE_URL),
    "tck-artifact-file": lambda: _artifact(_FILE),
    "tck-artifact-text": lambda: _artifact(Part(text="Generated text content")),
    "tck-artifact-data": lambda: _artifact(Part(data={"key": "value", "count": 42})),
    "tck-complete-task": None,
}

# 分几步推送的剧本：前缀 → 依次推送的产出物（文字、是不是接着上一块、是不是最后一块）
_Chunk = tuple[Part, bool, bool]
_STREAMS: dict[str, list[_Chunk]] = {
    "tck-stream-artifact-chunked": [(Part(text="chunk-1 "), True, False), (Part(text="chunk-2"), True, True)],
    "tck-stream-artifact-text": [(Part(text="Streamed text content"), False, True)],
    "tck-stream-artifact-file": [(_FILE, False, True)],
    "tck-stream-ordering-001": [(Part(text="Ordered output"), False, True)],
    "tck-stream-001": [(Part(text="Stream hello from TCK"), False, True)],
    "tck-stream-002": [],
    "tck-stream-003": [(Part(text="Stream task lifecycle"), False, True)],
}
_SLOW = "test-resubscribe-message-id"  # 要撑够久，套件才来得及断开重新订阅


def receive(engine: Engine, client: Student, agent: Student, message: Message) -> TaskRow | Message:
    """照官方剧本回一条消息。回的是任务；剧本要求“直接回一句话”时回消息。"""
    if message.role != Role.user:
        raise Refused("发给豚豚的消息 role 必须是 ROLE_USER", status=400, reason="INVALID_ARGUMENT")
    mid = message.message_id
    if message.task_id:  # 接着一个已有的任务说
        task = engine.task(message.task_id)
        if task.agent_id != agent.id or task.client_id != client.id:
            raise Refused("没有这个任务", status=404, reason="TASK_NOT_FOUND")
        if TaskState(task.state).terminal:
            raise Refused("这个任务已经结束了，不能再发消息", reason="UNSUPPORTED_OPERATION")
        if message.context_id and message.context_id != task.context_id:
            raise Refused("contextId 和这个任务的对不上", status=400, reason="INVALID_ARGUMENT")
        said = message.model_copy(update={"context_id": task.context_id})
        engine.log(task, client, agent, said, None, dedupe=False)
        engine.set_state(task, TaskState.completed, _says("Hello from TCK", task))
        return task
    if mid.startswith("tck-message-response"):
        return Message(
            message_id=str(uuid.uuid4()),
            role=Role.agent,
            parts=[Part(text="Direct message response")],
            context_id=message.context_id or str(uuid.uuid4()),
        )

    context_id = message.context_id or str(uuid.uuid4())
    task = engine.open_task(client, agent, context_id, message, dedupe=False)
    if mid.startswith("tck-input-required"):
        engine.set_state(task, TaskState.input_required, _says("需要你再补一句", task))
    elif mid.startswith("tck-reject-task"):
        engine.set_state(task, TaskState.rejected, _says("rejected", task))
    elif mid.startswith(_SLOW):
        wait = 2 * float(os.environ.get("TCK_STREAMING_TIMEOUT", "2.0"))
        engine.set_state(task, TaskState.working)
        engine.scripts.append((wait + STEP, _finish(task.id)))
    elif (script := _pick(_STREAMS, mid)) is not None:
        for index, step in enumerate(
            [_work(task.id), *(_push(task.id, c) for c in script), _finish(task.id)]
        ):
            engine.scripts.append((STEP * (index + 1), step))
    else:
        make = _pick(_ARTIFACTS, mid)
        if make is not None:
            engine.add_artifact(task, make())
        engine.set_state(task, TaskState.completed, _says("Hello from TCK", task))
    return task


def cancel(engine: Engine, task: TaskRow) -> None:
    if TaskState(task.state).terminal:
        raise Refused("这个任务已经结束，不能撤回", reason="TASK_NOT_CANCELABLE")
    engine.set_state(task, TaskState.canceled)


def _pick(table: dict[str, Any], message_id: str) -> Any:
    return next((value for prefix, value in table.items() if message_id.startswith(prefix)), None)


def _alive(engine: Engine, task_id: str) -> TaskRow | None:
    task = engine.session.get(TaskRow, task_id)
    return None if task is None or TaskState(task.state).terminal else task  # 中途被撤回就不再往下演


def _work(task_id: str) -> Callable[[Engine], None]:
    def step(engine: Engine) -> None:
        if task := _alive(engine, task_id):
            engine.set_state(task, TaskState.working)

    return step


def _push(task_id: str, chunk: _Chunk) -> Callable[[Engine], None]:
    part, append, last = chunk

    def step(engine: Engine) -> None:
        if task := _alive(engine, task_id):
            id_ = task.artifacts[-1]["artifactId"] if append and task.artifacts else None
            engine.add_artifact(task, _artifact(part, id_=id_), append=id_ is not None, last=last)

    return step


def _finish(task_id: str) -> Callable[[Engine], None]:
    def step(engine: Engine) -> None:
        if task := _alive(engine, task_id):
            engine.set_state(task, TaskState.completed)

    return step
