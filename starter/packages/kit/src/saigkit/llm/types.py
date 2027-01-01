"""大模型层的数据类型、错误和接口。"""

from __future__ import annotations

import base64
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from saigkit.settings import Role

Message = dict[str, Any]  # OpenAI 格式：{"role": "user", "content": "..."}


class LLMError(Exception):
    """大模型相关错误的基类。``code`` 会原样返回给前端。"""

    code = "llm_error"
    status = 502


class LLMNotConfigured(LLMError):
    code = "llm_not_configured"
    status = 503


class LLMUnavailable(LLMError):
    """主模型和备用模型都试过了，仍然失败。"""

    code = "llm_unavailable"


class LLMBadOutput(LLMError):
    """模型有回复，但纠正一次后仍不符合要求的结构。"""

    code = "llm_bad_output"


@dataclass(frozen=True, slots=True)
class LLMResult:
    text: str
    model: str
    ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class CallRecord:
    """一次调用的记录（成功或失败各记一条），评委可以在页面上当场查看。"""

    purpose: str
    role: str
    model: str
    ms: int
    ok: bool
    error: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


Recorder = Callable[[CallRecord], None]


def system(text: str) -> Message:
    return {"role": "system", "content": text}


def user(text: str, *images: tuple[bytes, str]) -> Message:
    """用户消息；``images`` 是若干 (图片字节, MIME 类型)，配合 role="vision" 使用。"""
    if not images:
        return {"role": "user", "content": text}
    parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for data, mime in images:
        url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
        parts.append({"type": "image_url", "image_url": {"url": url}})
    return {"role": "user", "content": parts}


def assistant(text: str) -> Message:
    return {"role": "assistant", "content": text}


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> str:
    """从模型回复里取出 JSON：去掉代码块围栏和前后的客套话。"""
    if m := _FENCE.search(text):
        text = m.group(1)
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        return text.strip()
    try:
        _, end = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return text[start:].strip()
    return text[start : start + end]


class LLM(ABC):
    """各题只依赖这个接口。真实实现见 client.py，测试替身见 fake.py。"""

    @abstractmethod
    def chat(
        self,
        messages: Sequence[Message],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.3,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResult:
        """一问一答。``purpose`` 写清这次调用是干什么的，会进调用记录。"""

    @abstractmethod
    def stream(
        self,
        messages: Sequence[Message],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.3,
    ) -> Iterator[str]:
        """流式回答，逐段产出文字。"""

    def structured[T: BaseModel](
        self,
        messages: Sequence[Message],
        schema: type[T],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.1,
    ) -> T:
        """让模型按 ``schema`` 输出并校验；不合格时把错误告诉模型，让它改一次。

        模型负责理解和表达，事实（价格、库存、金额）仍要由调用方用自己的数据核对。
        """
        rule = (
            "只输出一个 JSON 对象，不要解释，不要 Markdown 代码块。必须符合这个 JSON Schema：\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        convo: list[Message] = [system(rule), *messages]
        problem = ""
        for _ in range(2):
            reply = self.chat(convo, purpose=purpose, role=role, temperature=temperature, json_mode=True)
            try:
                return schema.model_validate_json(extract_json(reply.text))
            except ValidationError as exc:
                problem = "；".join(
                    f"{'.'.join(map(str, e['loc'])) or '整体'}: {e['msg']}" for e in exc.errors()[:8]
                )
                convo += [
                    assistant(reply.text),
                    user(f"上面的输出不合格：{problem}。请改正后重新输出完整的 JSON。"),
                ]
        raise LLMBadOutput(f"模型输出两次都不符合要求的结构：{problem}")
