"""真实客户端对着假的 HTTP 服务测：重试、换备用模型、空回复、结构化纠错、流式。"""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

from saigkit.llm import (
    CallRecord,
    FakeLLM,
    LLMBadOutput,
    LLMNotConfigured,
    LLMRateLimited,
    LLMUnavailable,
    OpenAICompatLLM,
    extract_json,
    system,
    user,
)
from saigkit.settings import Settings


def settings(**over: object) -> Settings:
    base = {
        "llm_base_url": "https://llm.test/v1",
        "llm_api_key": "k",
        "llm_model_fast": "fast-1",
        "llm_model_fallback": "backup-1",
    }
    return Settings(_env_file=None, **{**base, **over})  # type: ignore[arg-type]


def reply(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 5},
        },
    )


class Server:
    """按顺序吐出预设响应，并记下收到的请求体。"""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.queue = list(responses)
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def client(server: Server, **over: object) -> tuple[OpenAICompatLLM, list[CallRecord]]:
    records: list[CallRecord] = []
    llm = OpenAICompatLLM(
        settings(**over), recorder=records.append, transport=httpx.MockTransport(server), sleep=lambda _: None
    )
    return llm, records


def test_a_retry_on_the_same_model_is_not_reported_as_a_fallback() -> None:
    llm, _ = client(Server(httpx.Response(503, text="busy"), reply("好了")))

    result = llm.chat([user("hi")], purpose="x")

    assert (result.model, result.provenance.fallback_reason) == ("fast-1", "")


def test_upstream_error_text_never_reaches_the_caller_or_the_call_log() -> None:
    leak = '{"error":{"message":"Incorrect API key provided: sk-abc123"}}'
    llm, records = client(Server(httpx.Response(401, text=leak)))

    with pytest.raises(LLMUnavailable) as caught:
        llm.chat([user("hi")], purpose="问好")

    assert "sk-abc123" not in str(caught.value)
    assert "鉴权失败" in str(caught.value)
    assert [r.error for r in records] == ["鉴权失败"]  # 密钥不对：不重试，也不换模型


def test_a_timeout_goes_straight_to_the_fallback_model() -> None:
    server = Server(httpx.ReadTimeout("slow"), reply("备用答了"))
    llm, _ = client(server)

    result = llm.chat([user("hi")], purpose="x")

    assert [b["model"] for b in server.bodies] == ["fast-1", "backup-1"]
    assert result.provenance.fallback_reason == "首选模型 fast-1 超时，已换备用模型"


def test_truncated_output_is_retried_with_a_bigger_budget() -> None:
    cut = httpx.Response(
        200, json={"choices": [{"message": {"content": '{"a": '}, "finish_reason": "length"}]}
    )
    server = Server(cut, reply("完整"))
    llm, _ = client(server)

    assert llm.chat([user("hi")], purpose="x").text == "完整"
    assert [b["max_tokens"] for b in server.bodies] == [2000, 4000]


def test_the_total_deadline_stops_further_attempts() -> None:
    now = [0.0]
    server = Server(httpx.Response(500, text="boom"))
    llm = OpenAICompatLLM(
        settings(llm_deadline_s=10),
        transport=httpx.MockTransport(server),
        sleep=lambda _: now.__setitem__(0, now[0] + 11),
        clock=lambda: now[0],
    )

    with pytest.raises(LLMUnavailable):
        llm.chat([user("hi")], purpose="x")
    assert len(server.bodies) == 1


def test_a_failing_recorder_does_not_fail_the_call() -> None:
    def broken(_: CallRecord) -> None:
        raise RuntimeError("database is locked")

    llm = OpenAICompatLLM(settings(), recorder=broken, transport=httpx.MockTransport(Server(reply("好"))))

    assert llm.chat([user("hi")], purpose="x").text == "好"


def test_the_guard_runs_before_any_request() -> None:
    server = Server()

    def guard() -> None:
        raise LLMRateLimited("超限")

    llm = OpenAICompatLLM(settings(), guard=guard, transport=httpx.MockTransport(server))

    with pytest.raises(LLMRateLimited):
        llm.chat([user("hi")], purpose="x")
    assert server.bodies == []


def test_chat_returns_text_and_records_the_call() -> None:
    server = Server(reply("你好"))
    llm, records = client(server)

    result = llm.chat([user("hi")], purpose="问好")

    assert (result.text, result.model, result.completion_tokens) == ("你好", "fast-1", 5)
    assert result.provenance.fallback_reason == ""
    assert [(r.purpose, r.model, r.ok) for r in records] == [("问好", "fast-1", True)]


def test_max_tokens_never_goes_below_the_floor() -> None:
    server = Server(reply("ok"))
    llm, _ = client(server)

    llm.chat([user("hi")], purpose="x", max_tokens=50)

    assert server.bodies[0]["max_tokens"] == 2000


def test_empty_reply_and_5xx_are_retried_then_fallback_model_is_used() -> None:
    server = Server(reply("  "), httpx.Response(502, text="bad gateway"), reply("备用答了"))
    llm, records = client(server)

    result = llm.chat([user("hi")], purpose="x")

    assert result.model == "backup-1"
    assert result.provenance.source == "model"
    assert result.provenance.fallback_reason == "首选模型 fast-1 服务端错误，已换备用模型"
    assert [b["model"] for b in server.bodies] == ["fast-1", "fast-1", "backup-1"]
    assert [r.ok for r in records] == [False, False, True]


def test_timeout_is_retried_when_there_is_no_fallback_model() -> None:
    server = Server(httpx.ReadTimeout("slow"), reply("好了"))
    llm, _ = client(server, llm_model_fallback="")

    assert llm.chat([user("hi")], purpose="x").text == "好了"


def test_4xx_skips_straight_to_the_fallback_model() -> None:
    server = Server(httpx.Response(404, text="no such model"), reply("ok"))
    llm, _ = client(server)

    assert llm.chat([user("hi")], purpose="x").model == "backup-1"
    assert len(server.bodies) == 2


def test_all_models_failing_raises_unavailable() -> None:
    server = Server(*[httpx.Response(500, text="boom")] * 4)
    llm, records = client(server)

    with pytest.raises(LLMUnavailable):
        llm.chat([user("hi")], purpose="x")
    assert len(records) == 4


def test_unconfigured_raises_instead_of_silently_degrading() -> None:
    llm, _ = client(Server(), llm_base_url="", llm_model_fast="")

    with pytest.raises(LLMNotConfigured):
        llm.chat([user("hi")], purpose="x")


class Card(BaseModel):
    title: str
    urgent: bool


def test_structured_parses_fenced_json() -> None:
    server = Server(reply('好的：\n```json\n{"title": "修灯", "urgent": true}\n```'))
    llm, _ = client(server)

    parsed = llm.structured([user("灯坏了")], Card, purpose="整理")

    assert parsed.value == Card(title="修灯", urgent=True)
    assert parsed.provenance.model == "fast-1"
    assert server.bodies[0]["response_format"] == {"type": "json_object"}


def test_structured_feeds_the_validation_error_back_once() -> None:
    server = Server(reply('{"title": "修灯"}'), reply('{"title": "修灯", "urgent": false}'))
    llm, _ = client(server)

    parsed = llm.structured([user("灯坏了")], Card, purpose="整理")

    assert parsed.value.urgent is False
    assert "urgent" in server.bodies[1]["messages"][-1]["content"]


def test_structured_gives_up_after_one_correction() -> None:
    server = Server(reply("不知道"), reply("还是不知道"))
    llm, _ = client(server)

    with pytest.raises(LLMBadOutput):
        llm.structured([user("灯坏了")], Card, purpose="整理")


def test_provider_without_json_mode_is_remembered() -> None:
    server = Server(httpx.Response(400, text="response_format unsupported"), reply("{}"), reply("{}"))
    llm, _ = client(server)

    llm.chat([user("a")], purpose="x", json_mode=True)
    llm.chat([user("b")], purpose="x", json_mode=True)

    assert ["response_format" in b for b in server.bodies] == [True, False, False]


def test_an_unrelated_400_does_not_switch_json_mode_off() -> None:
    server = Server(httpx.Response(400, text="content filtered"), reply("{}"), reply("{}"))
    llm, _ = client(server)

    llm.chat([user("a")], purpose="x", json_mode=True)  # 首选被拒，备用答了
    llm.chat([user("b")], purpose="x", json_mode=True)

    assert all("response_format" in b for b in server.bodies)


def test_structured_sends_a_single_system_message() -> None:
    server = Server(reply('{"title": "修灯", "urgent": true}'))
    llm, _ = client(server)

    llm.structured([system("你是接单员"), user("灯坏了")], Card, purpose="整理")

    roles = [m["role"] for m in server.bodies[0]["messages"]]
    assert roles == ["system", "user"]
    assert server.bodies[0]["messages"][0]["content"].startswith("你是接单员")


def sse(*pieces: str) -> httpx.Response:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n\n" for p in pieces]
    return httpx.Response(200, text="".join(lines) + "data: [DONE]\n\n")


def test_stream_yields_pieces() -> None:
    llm, records = client(Server(sse("你", "好", "呀")))

    stream = llm.stream([user("hi")], purpose="聊天")

    assert "".join(stream) == "你好呀"
    assert stream.provenance.model == "fast-1"
    assert records[-1].ok


def test_stream_falls_back_when_nothing_was_sent_yet() -> None:
    llm, _ = client(Server(httpx.Response(503, text="busy"), sse("好")))

    stream = llm.stream([user("hi")], purpose="聊天")

    assert list(stream) == ["好"]
    assert list(stream) == []  # 已经读完
    assert stream.provenance.model == "fast-1"  # 同一个模型重试成功
    assert stream.provenance.fallback_reason == ""


def test_a_stream_that_ends_without_done_is_an_error_not_a_short_answer() -> None:
    cut = httpx.Response(200, text='data: {"choices": [{"delta": {"content": "先通知"}}]}\n\n')
    llm, records = client(Server(cut))
    stream = llm.stream([user("hi")], purpose="聊天")

    with pytest.raises(LLMUnavailable, match="回答中途断开"):
        list(stream)
    assert [r.ok for r in records] == [False]


def test_an_abandoned_stream_still_leaves_a_record() -> None:
    llm, records = client(Server(sse("你", "好")))
    pieces = iter(llm.stream([user("hi")], purpose="聊天"))

    next(pieces)
    pieces.close()  # 浏览器关了页面

    assert [(r.ok, r.error) for r in records] == [(False, "客户端中断")]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('<think>先想想 {字段}</think>{"a": 1}', '{"a": 1}'),
        ('{"a": 1}', '{"a": 1}'),
        ('当然可以。{"a": {"b": "}"}} 希望有帮助', '{"a": {"b": "}"}}'),
        ("```\n[1, 2]\n```", "[1, 2]"),
    ],
)
def test_extract_json(raw: str, expected: str) -> None:
    assert extract_json(raw) == expected


def test_fake_llm_fails_loudly_on_unscripted_purpose() -> None:
    with pytest.raises(AssertionError, match="没有为用途"):
        FakeLLM().chat([user("hi")], purpose="没准备")
