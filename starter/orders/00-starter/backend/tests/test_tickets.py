from __future__ import annotations

import io
import json

from fastapi.testclient import TestClient
from PIL import Image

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
    assert len([m for m in messages if m["role"] == "system"]) == 1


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
    assert "3 号楼电梯困人" in llm.calls[-1][1][-1]["content"]


def test_a_finished_answer_is_saved_and_survives_a_reload(client: TestClient, llm: FakeLLM) -> None:
    ticket = make_ticket(client, llm)
    llm.script("工单问答", "先通知电梯维保单位。")
    client.post(f"/api/tickets/{ticket['id']}/ask", json={"text": "该先通知谁？"})
    saved = client.get(f"/api/tickets/{ticket['id']}/answers").json()
    assert [(a["question"], a["text"]) for a in saved] == [("该先通知谁？", "先通知电梯维保单位。")]
    assert saved[0]["provenance"]["model"] == "fake"


def test_a_question_with_braces_does_not_break_the_prompt(client: TestClient, llm: FakeLLM) -> None:
    ticket = make_ticket(client, llm)
    llm.script("工单问答", "工单里没有写。")
    resp = client.post(f"/api/tickets/{ticket['id']}/ask", json={"text": "{ticket} 是什么 {0}？"})
    assert '"delta"' in resp.text
    assert '"error"' not in resp.text


def jpeg(size: tuple[int, int] = (3000, 2000)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "gray").save(out, "JPEG")
    return out.getvalue()


def test_a_photo_becomes_a_ticket_through_the_vision_model(client: TestClient, llm: FakeLLM) -> None:
    llm.script("看图整理工单", json.dumps(DRAFT, ensure_ascii=False))
    resp = client.post(
        "/api/tickets/photo", files={"photo": ("现场.jpg", jpeg(), "image/jpeg")}, data={"text": "电梯口"}
    )
    assert resp.status_code == 201, resp.text
    ticket = resp.json()
    assert ticket["has_photo"] is True
    assert ticket["raw_text"] == "电梯口"

    # 发给模型的是缩小后的图，不是 3000 像素的原图
    image_part = llm.calls[-1][1][-1]["content"][1]["image_url"]["url"]
    assert image_part.startswith("data:image/jpeg;base64,")
    stored = client.get(f"/api/tickets/{ticket['id']}/photo")
    assert stored.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(stored.content)).size) == 1568


def test_a_file_that_is_not_an_image_is_refused_before_any_model_call(
    client: TestClient, llm: FakeLLM
) -> None:
    resp = client.post("/api/tickets/photo", files={"photo": ("a.jpg", b"not an image", "image/jpeg")})
    assert resp.status_code == 422
    assert resp.json()["code"] == "http_422"
    assert llm.calls == []


def test_deleting_a_ticket_removes_its_photo_and_answers(client: TestClient, llm: FakeLLM) -> None:
    llm.script("看图整理工单", json.dumps(DRAFT, ensure_ascii=False))
    ticket = client.post(
        "/api/tickets/photo", files={"photo": ("a.jpg", jpeg((64, 64)), "image/jpeg")}
    ).json()
    llm.script("工单问答", "已通知。")
    client.post(f"/api/tickets/{ticket['id']}/ask", json={"text": "通知了吗？"})

    assert client.delete(f"/api/tickets/{ticket['id']}").status_code == 204
    assert client.get("/api/tickets").json() == []
    assert client.get(f"/api/tickets/{ticket['id']}/photo").status_code == 404


def test_errors_share_one_shape(client: TestClient) -> None:
    assert client.get("/api/tickets/999").json() == {"code": "http_404", "message": "没有这张工单"}
    too_short = client.post("/api/tickets", json={"text": "a"})
    assert too_short.status_code == 422
    assert too_short.json()["code"] == "invalid_input"


def test_health_and_ai_status(client: TestClient) -> None:
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/api/ai/status").json()["configured"] is False
