"""A2A 1.0 协议里本题用到的数据结构（HTTP+JSON 绑定）。

照官方定义写：https://github.com/a2aproject/A2A/blob/main/specification/a2a.proto
JSON 里字段名是小驼峰（messageId、contextId），枚举是全大写字符串（TASK_STATE_WORKING），
和官方 SDK 收发的完全一样，所以别人可以直接拿标准客户端来接。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

PROTOCOL_VERSION = "1.0"
JSON = "application/json"


class Wire(BaseModel):
    """所有协议对象的基类：对外小驼峰，代码里用下划线；不输出空字段。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    def wire(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude_none=True, mode="json")


class TaskState(StrEnum):
    submitted = "TASK_STATE_SUBMITTED"
    working = "TASK_STATE_WORKING"
    input_required = "TASK_STATE_INPUT_REQUIRED"
    auth_required = "TASK_STATE_AUTH_REQUIRED"
    completed = "TASK_STATE_COMPLETED"
    failed = "TASK_STATE_FAILED"
    canceled = "TASK_STATE_CANCELED"
    rejected = "TASK_STATE_REJECTED"

    @property
    def terminal(self) -> bool:
        return self in (TaskState.completed, TaskState.failed, TaskState.canceled, TaskState.rejected)


class Role(StrEnum):
    user = "ROLE_USER"  # 发起方（客户端）
    agent = "ROLE_AGENT"  # 被请求的豚豚（服务端）


class Part(Wire):
    """一段内容，四种里选一种：text 文字、data 结构化数据、raw 文件内容（base64）、url 文件地址。

    本题的扩展载荷都放在 data 里；raw 和 url 是协议规定的文件写法，互助单用不到，但照样能收能发。
    """

    text: str | None = Field(default=None, max_length=2000)
    data: Any | None = None
    raw: str | None = None
    url: str | None = None
    filename: str | None = None
    media_type: str | None = None
    metadata: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> Part:
        if sum(value is not None for value in (self.text, self.data, self.raw, self.url)) != 1:
            raise ValueError("Part 里 text、data、raw、url 必须有且只有一个")
        return self


class Message(Wire):
    message_id: str = Field(min_length=1, max_length=64)
    role: Role
    parts: list[Part] = Field(min_length=1, max_length=8)
    context_id: str | None = None
    task_id: str | None = None
    reference_task_ids: list[str] | None = Field(default=None, max_length=8)
    metadata: dict[str, Any] | None = None
    extensions: list[str] | None = None


class TaskStatus(Wire):
    state: TaskState
    message: Message | None = None
    timestamp: datetime | None = None


class Artifact(Wire):
    artifact_id: str
    name: str | None = None
    description: str | None = None
    parts: list[Part]


class Task(Wire):
    id: str
    context_id: str
    status: TaskStatus
    artifacts: list[Artifact] | None = None
    history: list[Message] | None = None
    metadata: dict[str, Any] | None = None


class SendMessageConfiguration(Wire):
    accepted_output_modes: list[str] | None = None
    history_length: int | None = Field(default=None, ge=0)
    # False（默认）：等到任务结束或者轮到对方说话再返回；True：收到就返回，之后自己查或者订阅
    return_immediately: bool = False


class SendMessageRequest(Wire):
    message: Message
    configuration: SendMessageConfiguration | None = None
    metadata: dict[str, Any] | None = None


class SendMessageResponse(Wire):
    """回的是任务，或者（不需要跟踪的一问一答）直接一条消息。"""

    task: Task | None = None
    message: Message | None = None


class ListTasksResponse(Wire):
    tasks: list[Task]
    next_page_token: str = ""
    page_size: int
    total_size: int


class TaskStatusUpdateEvent(Wire):
    task_id: str
    context_id: str
    status: TaskStatus


class TaskArtifactUpdateEvent(Wire):
    task_id: str
    context_id: str
    artifact: Artifact
    append: bool = False  # True：接在同一个 artifactId 之前发过的内容后面
    last_chunk: bool = True


class StreamResponse(Wire):
    """订阅一个任务时推送的事件：先推一次完整任务，之后每次状态变化推一条。"""

    task: Task | None = None
    message: Message | None = None
    status_update: TaskStatusUpdateEvent | None = None
    artifact_update: TaskArtifactUpdateEvent | None = None


class AgentInterface(Wire):
    url: str
    protocol_binding: str = "HTTP+JSON"
    tenant: str | None = None
    protocol_version: str = PROTOCOL_VERSION


class AgentExtension(Wire):
    uri: str
    description: str
    required: bool = False
    params: dict[str, Any] | None = None


class AgentCapabilities(Wire):
    streaming: bool = True
    push_notifications: bool = False
    extensions: list[AgentExtension] = []


class AgentSkill(Wire):
    id: str
    name: str
    description: str
    tags: list[str]
    examples: list[str] = []


class AgentProvider(Wire):
    url: str
    organization: str


class HTTPAuthSecurityScheme(Wire):
    scheme: str = "Bearer"
    description: str = ""


class SecurityScheme(Wire):
    http_auth_security_scheme: HTTPAuthSecurityScheme


class AgentCard(Wire):
    name: str
    description: str
    supported_interfaces: list[AgentInterface]
    provider: AgentProvider
    version: str
    documentation_url: str | None = None
    capabilities: AgentCapabilities
    security_schemes: dict[str, SecurityScheme] = {}
    security_requirements: list[dict[str, Any]] = []
    default_input_modes: list[str] = [JSON, "text/plain"]
    default_output_modes: list[str] = [JSON, "text/plain"]
    skills: list[AgentSkill]
    # 规范 8.4 节：对名片其余内容（按 RFC 8785 排好序）做的分离式 JWS 签名
    signatures: list[dict[str, str]] | None = None
