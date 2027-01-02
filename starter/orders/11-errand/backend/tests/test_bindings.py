"""两种调法（HTTP+JSON 和 JSON-RPC）做的是同一件事；协议自检豚豚照官方剧本回话。

完整的官方一致性测试要另外下载套件，见 tools/run_tck.py；这里留几条不依赖外部的，平时就能跑。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11.testing import ScriptedLLM

from saigkit import Settings

V = {"A2A-Version": "1.0"}


@pytest.fixture
def tck(llm: ScriptedLLM, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """打开了“协议自检豚豚”的服务。"""
    from order11.wiring import build

    monkeypatch.setenv("ERRAND_MANUAL_JOBS", "1")
    monkeypatch.setenv("ERRAND_CONFORMANCE", "1")
    with TestClient(build(settings=Settings(_env_file=None), llm=llm, database_url="sqlite://")) as http:
        yield http


def _text(prefix: str) -> dict[str, Any]:
    message = {
        "messageId": f"{prefix}-{uuid.uuid4().hex[:6]}",
        "role": "ROLE_USER",
        "parts": [{"text": "hi"}],
    }
    return {"message": message}


def _rpc(http: TestClient, method: str, params: dict[str, Any], **headers: str) -> dict[str, Any]:
    body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
    reply = http.post("/a2a/tck/rpc", json=body, headers={**V, **headers})
    assert reply.status_code == 200  # JSON-RPC 的业务错误也回 200，错误在 error 里（只有没带令牌回 401）
    return dict(reply.json())


def _events(raw: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ")]


def test_self_check_agent_is_absent_unless_switched_on(client: TestClient) -> None:
    assert client.get("/a2a/tck/.well-known/agent-card.json").status_code == 404
    assert all("自检" not in card["name"] for card in client.get("/a2a/agents").json())


def test_same_task_through_both_bindings(tck: TestClient) -> None:
    sent = _rpc(tck, "SendMessage", _text("tck-artifact-data"))["result"]["task"]
    assert sent["status"]["state"] == "TASK_STATE_COMPLETED"
    assert sent["artifacts"][0]["parts"][0]["data"] == {"key": "value", "count": 42}

    over_http = tck.get(f"/a2a/tck/tasks/{sent['id']}", headers=V).json()
    over_rpc = _rpc(tck, "GetTask", {"id": sent["id"]})["result"]
    assert over_http == over_rpc


def test_card_lists_both_bindings(tck: TestClient) -> None:
    interfaces = tck.get("/a2a/tck/.well-known/agent-card.json").json()["supportedInterfaces"]
    assert [i["protocolBinding"] for i in interfaces] == ["HTTP+JSON", "JSONRPC"]
    assert interfaces[1]["url"].endswith("/a2a/tck/rpc")


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("{not json", -32700),
        ('{"jsonrpc": "1.0", "id": 1, "method": "GetTask"}', -32600),
        ('{"jsonrpc": "2.0", "id": 1, "method": "tasks/get"}', -32601),
        ('{"jsonrpc": "2.0", "id": 1, "method": "GetTask", "params": {}}', -32602),
        ('{"jsonrpc": "2.0", "id": 1, "method": "GetTask", "params": {"id": "nope"}}', -32001),
        ('{"jsonrpc": "2.0", "id": 1, "method": "CancelTask", "params": {"id": "nope"}}', -32001),
        ('{"jsonrpc": "2.0", "id": 1, "method": "ListTaskPushNotificationConfigs", "params": {}}', -32003),
        ('{"jsonrpc": "2.0", "id": 1, "method": "GetExtendedAgentCard"}', -32004),
    ],
)
def test_jsonrpc_error_codes(tck: TestClient, body: str, code: int) -> None:
    reply = tck.post("/a2a/tck/rpc", content=body, headers={**V, "Content-Type": "application/json"})
    assert reply.status_code == 200
    assert reply.json()["error"]["code"] == code


def test_jsonrpc_without_version_is_refused(tck: TestClient) -> None:
    reply = tck.post("/a2a/tck/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ListTasks", "params": {}})
    error = reply.json()["error"]
    assert error["code"] == -32009
    assert error["data"][0]["reason"] == "VERSION_NOT_SUPPORTED"


def test_stream_starts_with_the_task_and_both_bindings_agree(tck: TestClient) -> None:
    """流的第一条一定是完整任务。测试里没有“过一会儿”，剧本一口气演完，所以这一条已经是结束状态；
    中间一条条的状态和分块事件由官方套件对着真实服务验（tools/run_tck.py）。"""
    sent = _text("tck-stream-artifact-chunked")
    http_events = _events(tck.post("/a2a/tck/message:stream", json=sent, headers=V).text)
    body = {"jsonrpc": "2.0", "id": 9, "method": "SendStreamingMessage", "params": sent}
    rpc_events = [e["result"] for e in _events(tck.post("/a2a/tck/rpc", json=body, headers=V).text)]

    for events in (http_events, rpc_events):
        task = events[0]["task"]
        assert task["status"]["state"] == "TASK_STATE_COMPLETED"
        assert "".join(p["text"] for p in task["artifacts"][0]["parts"]) == "chunk-1 chunk-2"  # 两块拼成一份


def test_message_only_reply_and_follow_up(tck: TestClient) -> None:
    direct = tck.post("/a2a/tck/message:send", json=_text("tck-message-response"), headers=V).json()
    assert "task" not in direct
    assert direct["message"]["role"] == "ROLE_AGENT"

    waiting = tck.post("/a2a/tck/message:send", json=_text("tck-input-required"), headers=V).json()["task"]
    assert waiting["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    more = _text("tck-complete-task")
    more["message"]["taskId"] = waiting["id"]
    finished = tck.post("/a2a/tck/message:send", json=more, headers=V).json()["task"]
    assert (finished["id"], finished["status"]["state"]) == (waiting["id"], "TASK_STATE_COMPLETED")
    again = tck.post("/a2a/tck/message:send", json=more, headers=V)
    assert again.json()["error"]["details"][0]["reason"] == "UNSUPPORTED_OPERATION"


def test_list_pages_and_hides_artifacts_by_default(tck: TestClient) -> None:
    for _ in range(3):
        tck.post("/a2a/tck/message:send", json=_text("tck-artifact-text"), headers=V)
    first = tck.get("/a2a/tck/tasks", params={"pageSize": 2}, headers=V).json()
    assert (len(first["tasks"]), first["totalSize"]) == (2, 3)
    assert all("artifacts" not in task for task in first["tasks"])
    rest = tck.get(
        "/a2a/tck/tasks", params={"pageSize": 2, "pageToken": first["nextPageToken"]}, headers=V
    ).json()
    assert (len(rest["tasks"]), rest["nextPageToken"]) == (1, "")
    assert tck.get("/a2a/tck/tasks", params={"pageToken": "abc"}, headers=V).status_code == 400


def test_jsonrpc_notification_gets_no_reply_and_does_nothing(tck: TestClient) -> None:
    """不带 id 的请求是 JSON-RPC 的“通知”：不许回内容。这里的方法都要看结果，所以通知也不执行。"""
    before = _rpc(tck, "ListTasks", {})["result"]["totalSize"]
    body = {"jsonrpc": "2.0", "method": "SendMessage", "params": _text("tck-artifact-data")}
    reply = tck.post("/a2a/tck/rpc", json=body, headers=V)
    assert (reply.status_code, reply.content) == (204, b"")
    assert _rpc(tck, "ListTasks", {})["result"]["totalSize"] == before
