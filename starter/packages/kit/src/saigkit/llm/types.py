"""大模型层的数据类型、错误和接口。"""

from __future__ import annotations

import base64
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal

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


class LLMRateLimited(LLMError):
    """本小时的调用数到了上限（LLM_MAX_CALLS_PER_HOUR），先拒绝，保住密钥额度。"""

    code = "llm_rate_limited"
    status = 429


class LLMBadOutput(LLMError):
    """模型有回复，但纠正一次后仍不符合要求的结构。"""

    code = "llm_bad_output"


class Provenance(BaseModel):
    """一条输出是怎么来的。接口原样返回给前端，页面照着标，不替模型说好话。

    - ``source="model"``：大模型生成，``model`` 是实际作答的模型；
    - ``source="rule"``：我们自己的规则或模板生成，没有经过大模型；
    - ``fallback_reason``：没按首选方式生成时写明原因（主模型失败换了备用模型，或模型不可用退到规则）。
    """

    source: Literal["model", "rule"]
    model: str = ""
    ms: int = 0
    fallback_reason: str = ""

    @classmethod
    def rule(cls, reason: str = "") -> Provenance:
        """规则或模板生成的内容用它标注；``reason`` 写明为什么没用大模型。"""
        return cls(source="rule", fallback_reason=reason)


@dataclass(frozen=True, slots=True)
class LLMResult:
    text: str
    model: str
    ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    fallback_reason: str = ""  # 不是首选模型作答时，首选模型失败的原因

    @property
    def provenance(self) -> Provenance:
        return Provenance(source="model", model=self.model, ms=self.ms, fallback_reason=self.fallback_reason)


@dataclass(frozen=True, slots=True)
class Parsed[T: BaseModel]:
    """结构化输出：校验过的数据，加上它的来源。"""

    value: T
    provenance: Provenance


class TextStream:
    """流式回答：逐段迭代出文字；迭代结束后 ``provenance`` 才有值。"""

    def __init__(self, pieces: Iterator[str], provenance: Callable[[], Provenance]) -> None:
        self._pieces = pieces
        self._provenance = provenance

    def __iter__(self) -> Iterator[str]:
        return self._pieces

    @property
    def provenance(self) -> Provenance:
        return self._provenance()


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
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


def extract_json(text: str) -> str:
    """从模型回复里取出 JSON：去掉推理模型的思考段、代码块围栏和前后的客套话。"""
    text = _THINK.sub("", text)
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
        max_tokens: int | None = None,
    ) -> TextStream:
        """流式回答，逐段产出文字。"""

    def structured[T: BaseModel](
        self,
        messages: Sequence[Message],
        schema: type[T],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.1,
    ) -> Parsed[T]:
        """让模型按 ``schema`` 输出并校验；不合格时把错误告诉模型，让它改一次。

        模型负责理解和表达，事实（价格、库存、金额）仍要由调用方用自己的数据核对。
        """
        rule = (
            "只输出一个 JSON 对象，不要解释，不要 Markdown 代码块。必须符合这个 JSON Schema：\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        # 只发一条 system 消息：有的接口不收两条，或者只认第一条
        if messages and messages[0]["role"] == "system" and isinstance(messages[0]["content"], str):
            convo: list[Message] = [system(f"{messages[0]['content']}\n\n{rule}"), *messages[1:]]
        else:
            convo = [system(rule), *messages]
        problem = ""
        for _ in range(2):
            reply = self.chat(convo, purpose=purpose, role=role, temperature=temperature, json_mode=True)
            try:
                return Parsed(schema.model_validate_json(extract_json(reply.text)), reply.provenance)
            except ValidationError as exc:
                problem = "；".join(
                    f"{'.'.join(map(str, e['loc'])) or '整体'}: {e['msg']}" for e in exc.errors()[:8]
                )
                convo += [
                    assistant(reply.text),
                    user(f"上面的输出不合格：{problem}。请改正后重新输出完整的 JSON。"),
                ]
        raise LLMBadOutput(f"模型输出两次都不符合要求的结构：{problem}")
