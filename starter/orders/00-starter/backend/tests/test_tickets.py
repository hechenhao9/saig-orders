from __future__ import annotations

import json

from fastapi.testclient import TestClient

from saigkit.llm import FakeLLM

DRAFT = {
    "title": "3 号楼电梯困人",
    "category": "报修",
    "urgency": "high",
    "summary": "住户反映 3 号楼电梯停在 5 楼，有人被困。",
    "steps": ["值班员立即通知电梯维保单位", "安保到 5 楼安抚被困人员"],
}


def make_ticket(client: TestClient, llm: FakeLLM) -> dict:
    llm.script("整理工单", json.dumps(DRAFT, ensure_ascii=False))
    resp = client.post("/api/tickets", json={"text": "3号楼电梯卡在5楼了，里面有人！"})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_one_sentence_becomes_a_saved_structured_ticket(client: TestClient, llm: FakeLLM) -> None:
    ticket = make_ticket(client, llm)

    assert ticket["urgency"] == "high"
    assert ticket["raw_text"] == "3号楼电梯卡在5楼了，里面有人！"
    assert ticket["status"] == "open"
    assert ticket["provenance"] == {"source": "model", "model": "fake", "ms": 0, "fallback_reason": ""}
    assert client.get("/api/tickets").json()[0]["id"] == ticket["id"]


def test_the_model_sees_the_user_text_and_the_schema(client: TestClient, llm: FakeLLM) -> None:
    make_ticket(client, llm)

    _, messages = llm.calls[0]
    assert "JSON Schema" in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "3号楼电梯卡在5楼了，里面有人！"}


def test_bad_model_output_is_a_502_and_nothing_is_saved(client: TestClient, llm: FakeLLM) -> None:
    llm.script("整理工单", "我不太确定", '{"title": "x"}')

    resp = client.post("/api/tickets", json={"text": "电梯坏了电梯坏了"})

    assert resp.status_code == 502
    assert resp.json()["code"] == "llm_bad_output"
    assert client.get("/api/tickets").json() == []


def test_status_can_be_updated(client: TestClient, llm: FakeLLM) -> None:
    ticket = make_ticket(client, llm)

    resp = client.patch(f"/api/tickets/{ticket['id']}", json={"status": "done"})

    assert resp.json()["status"] == "done"
    assert client.get(f"/api/tickets/{ticket['id']}").json()["status"] == "done"


def test_asking_streams_an_answer_grounded_in_the_ticket(client: TestClient, llm: FakeLLM) -> None:
    ticket = make_ticket(client, llm)
    llm.script("工单问答", "电梯停在 5 楼，已通知维保。")

    resp = client.post(f"/api/tickets/{ticket['id']}/ask", json={"text": "现在什么情况？"})

    events = [json.loads(line[5:]) for line in resp.text.splitlines() if line.startswith("data: {")]
    assert "".join(e.get("delta", "") for e in events) == "电梯停在 5 楼，已通知维保。"
    assert events[-1] == {"provenance": {"source": "model", "model": "fake", "ms": 0, "fallback_reason": ""}}
    assert resp.text.rstrip().endswith("data: [DONE]")
    assert "3 号楼电梯困人" in llm.calls[-1][1][0]["content"]


def test_errors_share_one_shape(client: TestClient) -> None:
    assert client.get("/api/tickets/999").json() == {"code": "http_404", "message": "没有这张工单"}
    too_short = client.post("/api/tickets", json={"text": "a"})
    assert too_short.status_code == 422
    assert too_short.json()["code"] == "invalid_input"


def test_health_and_ai_status(client: TestClient) -> None:
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/api/ai/status").json()["configured"] is False
