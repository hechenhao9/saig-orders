"""OpenAI 兼容接口的客户端。

2026 年比赛里踩过的坑都固化在这里：

- 空回复和被截断的回复算失败（推理模型额度不够时会返回空字符串），所以 max_tokens 有下限；
- 超时、限流、5xx 先重试，再换备用模型；整次调用有总时限，不让评委对着转圈等几分钟；
- 每次调用都记一条记录，失败也记；记录写不进去不影响调用本身；
- 没配置就明确报错，不悄悄退回规则程序；
- 上游的报错原文只进服务端日志，给页面的只有一句归类后的原因（原文里可能带密钥片段）。
"""

from __future__ import annotations

import json
import logging
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from typing import Any

import httpx

from saigkit.llm.types import (
    LLM,
    CallRecord,
    LLMNotConfigured,
    LLMResult,
    LLMUnavailable,
    Message,
    Provenance,
    Recorder,
    TextStream,
)
from saigkit.settings import Role, Settings

log = logging.getLogger("saigkit.llm")

_TRIES_PER_MODEL = 2
_THROTTLED = {408, 409, 425, 429}
_AUTH = {401, 403}


class _Failure(Exception):
    """一次尝试失败。``reason`` 是给人看的归类，``detail`` 是上游原文（只进日志）。"""

    def __init__(
        self,
        reason: str,
        detail: str = "",
        *,
        retry_same_model: bool = True,
        give_up: bool = False,
        grow_budget: bool = False,
        status: int = 0,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail
        self.retry_same_model = retry_same_model  # False：这个模型再试没有意义，直接换下一个
        self.give_up = give_up  # True：换模型也没用（密钥不对）
        self.grow_budget = grow_budget  # True：输出被截断，下一次把 max_tokens 翻倍
        self.status = status


class _Attempts:
    """重试计划：依次给出（模型，开始时刻）。每个模型最多试两次，超过总时限就停。

    调用方每次失败后把原因写到 ``last``，这里据此决定重试、换模型还是放弃。
    """

    def __init__(
        self,
        *,
        models: list[str],
        deadline: float,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self.last: _Failure | None = None
        self._models = models
        self._deadline = deadline
        self._clock = clock
        self._sleep = sleep

    def __iter__(self) -> Iterator[tuple[str, float]]:
        for position, model in enumerate(self._models):
            has_next_model = position + 1 < len(self._models)
            for attempt in range(_TRIES_PER_MODEL):
                if attempt or position:
                    self._sleep(0.5 * attempt)
                    if self._clock() >= self._deadline:
                        return
                yield model, time.perf_counter()
                failure = self.last
                if failure is None or failure.give_up:
                    return
                # 超时说明这个模型现在慢，有备用模型就别再等它一轮
                if not failure.retry_same_model or (failure.reason == "超时" and has_next_model):
                    break


def _noop(_: CallRecord) -> None:
    return None


class OpenAICompatLLM(LLM):
    def __init__(
        self,
        settings: Settings,
        *,
        recorder: Recorder = _noop,
        guard: Callable[[], None] = lambda: None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """``guard`` 在每次调用前执行，用来限流：超限时由它抛出异常。"""
        self._settings = settings
        self._record = recorder
        self._guard = guard
        self._sleep = sleep
        self._clock = clock
        self._no_json_mode: set[str] = set()  # 实测不认 response_format 的模型
        self._http = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.llm_api_key.get_secret_value()}"},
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
        attempts = self._attempts(role)
        for model, started in attempts:
            try:
                result = self._chat_once({**body, "model": model}, json_mode, role, started)
            except _Failure as failure:
                attempts.last = failure
                self._log(purpose, role, model, started, failure=failure)
                if failure.grow_budget:
                    body["max_tokens"] *= 2
            else:
                self._log(purpose, role, model, started, result=result)
                return replace(result, fallback_reason=self._fallback_reason(role, model, attempts.last))
        raise self._unavailable(purpose, attempts.last)

    def stream(
        self,
        messages: Sequence[Message],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.3,
        max_tokens: int | None = None,
    ) -> TextStream:
        body = {**self._body(messages, temperature, max_tokens), "stream": True}
        done: list[Provenance] = []

        def pieces() -> Iterator[str]:
            attempts = self._attempts(role)
            for model, started in attempts:
                sent_any = settled = False
                try:
                    for piece in self._stream_once({**body, "model": model}, role):
                        sent_any = True
                        yield piece
                except _Failure as failure:
                    settled = True
                    attempts.last = failure
                    self._log(purpose, role, model, started, failure=failure)
                    if sent_any:  # 已经吐了一半就不能重来，否则用户会看到两段拼在一起
                        raise self._unavailable(purpose, failure) from failure
                    continue
                finally:
                    if not settled and sent_any and sys.exc_info()[0] is GeneratorExit:
                        # 浏览器关了页面，生成器被提前收回：照样留一条记录
                        self._log(purpose, role, model, started, failure=_Failure("客户端中断"))
                result = LLMResult("", model, _elapsed_ms(started))
                self._log(purpose, role, model, started, result=result)
                reason = self._fallback_reason(role, model, attempts.last)
                done.append(replace(result, fallback_reason=reason).provenance)
                return
            raise self._unavailable(purpose, attempts.last)

        def provenance() -> Provenance:
            if not done:
                raise RuntimeError("流还没有读完，来源未知")
            return done[0]

        return TextStream(pieces(), provenance)

    # ------------------------------------------------------------------ 重试策略
    def _models(self, role: Role) -> list[str]:
        if not self._settings.llm_configured:
            raise LLMNotConfigured("还没有配置大模型：把 .env.example 复制成 .env 并填写，然后重启后端")
        primary = self._settings.model_for(role)
        fallback = self._settings.llm_model_fallback
        return [primary, fallback] if fallback and fallback != primary else [primary]

    def _attempts(self, role: Role) -> _Attempts:
        self._guard()
        return _Attempts(
            models=self._models(role),
            deadline=self._clock() + self._settings.llm_deadline_s,
            clock=self._clock,
            sleep=self._sleep,
        )

    def _fallback_reason(self, role: Role, model: str, last: _Failure | None) -> str:
        primary = self._settings.model_for(role)
        if model == primary or last is None:
            return ""  # 同一个模型重试成功不算降级
        return f"首选模型 {primary} {last.reason}，已换备用模型"

    def _unavailable(self, purpose: str, last: _Failure | None) -> LLMUnavailable:
        reason = last.reason if last else "超过总时限"
        hint = "请检查 .env 里的 LLM_API_KEY" if last and last.give_up else "请稍后重试"
        return LLMUnavailable(f"大模型暂时不可用（{purpose}：{reason}），{hint}")

    # ------------------------------------------------------------------ 单次请求
    def _body(
        self, messages: Sequence[Message], temperature: float, max_tokens: int | None
    ) -> dict[str, Any]:
        floor = self._settings.llm_min_tokens
        return {
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max(max_tokens or floor, floor),
        }

    def _timeout(self, role: Role) -> httpx.Timeout:
        return httpx.Timeout(self._settings.timeout_for(role), connect=10)

    def _chat_once(self, body: dict[str, Any], json_mode: bool, role: Role, started: float) -> LLMResult:
        model = body["model"]
        if json_mode and model not in self._no_json_mode:
            try:
                data = self._post({**body, "response_format": {"type": "json_object"}}, role)
            except _Failure as failure:
                if failure.status != 400 or not _mentions_json_mode(failure.detail):
                    raise
                self._no_json_mode.add(model)  # 这个模型不认 response_format，以后不再带
                data = self._post(body, role)
        else:
            data = self._post(body, role)
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise _Failure("回复格式不对", str(data)[:300]) from exc
        if choice.get("finish_reason") == "length":
            raise _Failure("输出被截断", grow_budget=True)
        if not text.strip():
            raise _Failure("空回复")
        usage = data.get("usage") or {}
        return LLMResult(
            text=text,
            model=model,
            ms=_elapsed_ms(started),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )

    def _post(self, body: dict[str, Any], role: Role) -> dict[str, Any]:
        try:
            resp = self._http.post("chat/completions", json=body, timeout=self._timeout(role))
        except httpx.HTTPError as exc:
            raise _transport_failure(exc) from exc
        _raise_for_status(resp.status_code, resp.text)
        try:
            data = resp.json()
        except ValueError as exc:
            raise _Failure("回复格式不对", resp.text[:300]) from exc
        if not isinstance(data, dict):
            raise _Failure("回复格式不对", resp.text[:300])
        return data

    def _stream_once(self, body: dict[str, Any], role: Role) -> Iterator[str]:
        ended = sent_any = False
        try:
            with self._http.stream(
                "POST", "chat/completions", json=body, timeout=self._timeout(role)
            ) as resp:
                if resp.status_code != 200:
                    resp.read()
                    _raise_for_status(resp.status_code, resp.text)
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        ended = True
                        break
                    try:
                        choice = json.loads(payload)["choices"][0]
                    except (ValueError, KeyError, IndexError, TypeError):
                        continue
                    if delta := (choice.get("delta") or {}).get("content"):
                        sent_any = True
                        yield delta
                    if finish := choice.get("finish_reason"):
                        ended = True
                        if finish == "length":
                            raise _Failure("输出被截断", retry_same_model=False)
        except httpx.HTTPError as exc:
            raise _transport_failure(exc) from exc
        if not sent_any:
            raise _Failure("空回复")
        if not ended:
            raise _Failure("回答中途断开")

    def _log(
        self,
        purpose: str,
        role: str,
        model: str,
        started: float,
        *,
        result: LLMResult | None = None,
        failure: _Failure | None = None,
    ) -> None:
        if failure is not None:
            log.warning("大模型调用失败 %s/%s：%s %s", purpose, model, failure.reason, failure.detail)
        record = CallRecord(
            purpose=purpose,
            role=role,
            model=model,
            ms=_elapsed_ms(started),
            ok=result is not None,
            error=failure.reason if failure else "",
            prompt_tokens=result.prompt_tokens if result else None,
            completion_tokens=result.completion_tokens if result else None,
        )
        try:
            self._record(record)
        except Exception:  # 记录是旁路：写不进去只记日志，不能让一次成功的调用因此失败
            log.exception("大模型调用记录写入失败")


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _mentions_json_mode(detail: str) -> bool:
    lowered = detail.lower()
    return "response_format" in lowered or "json_object" in lowered


def _transport_failure(exc: httpx.HTTPError) -> _Failure:
    detail = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, httpx.TimeoutException):
        return _Failure("超时", detail)
    return _Failure("连不上接口", detail)


def _raise_for_status(status: int, text: str) -> None:
    if status == 200:
        return
    detail = f"HTTP {status}: {text[:300]}"
    if status in _AUTH:
        raise _Failure("鉴权失败", detail, give_up=True, status=status)
    if status in _THROTTLED:
        raise _Failure("被限流", detail, status=status)
    if status >= 500:
        raise _Failure("服务端错误", detail, status=status)
    raise _Failure("请求被拒绝", detail, retry_same_model=False, status=status)


__all__ = ["OpenAICompatLLM"]
