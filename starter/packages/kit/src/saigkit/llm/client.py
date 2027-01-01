"""OpenAI 兼容接口的客户端。

2026 年比赛里踩过的坑都固化在这里：

- 空回复算失败（推理模型额度不够时会返回空字符串），所以 max_tokens 有下限；
- 超时、限流、5xx 先重试一次，再换备用模型；
- 每次调用都记一条记录，失败也记；
- 没配置就明确报错，不悄悄退回规则程序。
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from typing import Any

import httpx

from saigkit.llm.types import (
    LLM,
    CallRecord,
    LLMError,
    LLMNotConfigured,
    LLMResult,
    LLMUnavailable,
    Message,
    Provenance,
    Recorder,
    TextStream,
)
from saigkit.settings import Role, Settings

_RETRYABLE_STATUS = {408, 409, 425, 429}
_TRIES_PER_MODEL = 2


class _Retryable(Exception):
    """值得再试一次的失败：超时、断线、限流、服务端错误、空回复。"""


class _Rejected(Exception):
    """接口明确拒绝（4xx）：同一个模型再试没有意义，换下一个模型。"""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status


def _noop(_: CallRecord) -> None:
    return None


class OpenAICompatLLM(LLM):
    def __init__(
        self,
        settings: Settings,
        *,
        recorder: Recorder = _noop,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._record = recorder
        self._sleep = sleep
        self._json_mode_supported = True
        self._http = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.llm_api_key.get_secret_value()}"},
            timeout=httpx.Timeout(settings.llm_timeout_s, connect=10),
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    # ------------------------------------------------------------------ 对外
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
        body = self._body(messages, temperature, max_tokens)
        last: Exception | None = None
        for model in self._models(role):
            for attempt in range(_TRIES_PER_MODEL):
                started = time.perf_counter()
                try:
                    result = self._chat_once({**body, "model": model}, json_mode, started)
                except _Retryable as exc:
                    last = exc
                    self._log(purpose, role, model, started, error=str(exc))
                    if attempt + 1 < _TRIES_PER_MODEL:
                        self._sleep(0.5 * (attempt + 1))
                except _Rejected as exc:
                    last = exc
                    self._log(purpose, role, model, started, error=str(exc))
                    break
                else:
                    self._log(purpose, role, model, started, result=result)
                    return replace(result, fallback_reason=_why_not_primary(last))
        raise LLMUnavailable(f"大模型调用失败（{purpose}）：{last}") from last

    def stream(
        self,
        messages: Sequence[Message],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.3,
    ) -> TextStream:
        body = {**self._body(messages, temperature, None), "stream": True}
        done: list[Provenance] = []

        def pieces() -> Iterator[str]:
            last: Exception | None = None
            for model in self._models(role):
                started = time.perf_counter()
                sent_any = False
                try:
                    for piece in self._stream_once({**body, "model": model}):
                        sent_any = True
                        yield piece
                    if not sent_any:
                        raise _Retryable("空回复")
                except (_Retryable, _Rejected) as exc:
                    last = exc
                    self._log(purpose, role, model, started, error=str(exc))
                    if sent_any:  # 已经吐了一半就不能换模型重来，否则用户会看到两段拼在一起
                        break
                else:
                    result = LLMResult(
                        "", model, _elapsed_ms(started), fallback_reason=_why_not_primary(last)
                    )
                    self._log(purpose, role, model, started, result=result)
                    done.append(result.provenance)
                    return
            raise LLMUnavailable(f"大模型调用失败（{purpose}）：{last}") from last

        def provenance() -> Provenance:
            if not done:
                raise RuntimeError("流还没有读完，来源未知")
            return done[0]

        return TextStream(pieces(), provenance)

    # ------------------------------------------------------------------ 内部
    def _models(self, role: Role) -> list[str]:
        if not self._settings.llm_configured:
            raise LLMNotConfigured("还没有配置大模型：把 .env.example 复制成 .env 并填写")
        primary = self._settings.model_for(role)
        fallback = self._settings.llm_model_fallback
        return [primary, fallback] if fallback and fallback != primary else [primary]

    def _body(
        self, messages: Sequence[Message], temperature: float, max_tokens: int | None
    ) -> dict[str, Any]:
        floor = self._settings.llm_min_tokens
        return {
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max(max_tokens or floor, floor),
        }

    def _chat_once(self, body: dict[str, Any], json_mode: bool, started: float) -> LLMResult:
        if json_mode and self._json_mode_supported:
            try:
                data = self._post({**body, "response_format": {"type": "json_object"}})
            except _Rejected as exc:
                if exc.status != 400:
                    raise
                self._json_mode_supported = False  # 这家接口不认 response_format，以后不再带
                data = self._post(body)
        else:
            data = self._post(body)
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise _Retryable(f"回复格式不对：{str(data)[:200]}") from exc
        if not text.strip():
            raise _Retryable("空回复")
        usage = data.get("usage") or {}
        return LLMResult(
            text=text,
            model=body["model"],
            ms=_elapsed_ms(started),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = self._http.post("chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise _Retryable(f"{type(exc).__name__}: {exc}") from exc
        _raise_for_status(resp.status_code, resp.text)
        try:
            data = resp.json()
        except ValueError as exc:
            raise _Retryable(f"不是 JSON：{resp.text[:200]}") from exc
        if not isinstance(data, dict):
            raise _Retryable(f"回复格式不对：{resp.text[:200]}")
        return data

    def _stream_once(self, body: dict[str, Any]) -> Iterator[str]:
        try:
            with self._http.stream("POST", "chat/completions", json=body) as resp:
                if resp.status_code != 200:
                    resp.read()
                    _raise_for_status(resp.status_code, resp.text)
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        return
                    try:
                        delta = json.loads(payload)["choices"][0]["delta"].get("content")
                    except (ValueError, KeyError, IndexError, AttributeError):
                        continue
                    if delta:
                        yield delta
        except httpx.HTTPError as exc:
            raise _Retryable(f"{type(exc).__name__}: {exc}") from exc

    def _log(
        self,
        purpose: str,
        role: str,
        model: str,
        started: float,
        *,
        result: LLMResult | None = None,
        error: str = "",
    ) -> None:
        self._record(
            CallRecord(
                purpose=purpose,
                role=role,
                model=model,
                ms=_elapsed_ms(started),
                ok=result is not None,
                error=error[:500],
                prompt_tokens=result.prompt_tokens if result else None,
                completion_tokens=result.completion_tokens if result else None,
            )
        )


def _why_not_primary(last: Exception | None) -> str:
    return f"首选模型失败，已换备用模型：{last}"[:200] if last else ""


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _raise_for_status(status: int, text: str) -> None:
    if status == 200:
        return
    detail = text[:300]
    if status >= 500 or status in _RETRYABLE_STATUS:
        raise _Retryable(f"HTTP {status}: {detail}")
    raise _Rejected(status, detail)


__all__ = ["LLMError", "OpenAICompatLLM"]
