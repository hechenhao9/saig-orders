"""一整单从一句话走到放款，以及几条岔路。"""

from __future__ import annotations

from fastapi.testclient import TestClient
from order11.testing import LUNCH, ScriptedLLM

ME = "s05"  # 沈星河，东3舍


def say(client: TestClient, llm: ScriptedLLM, card: dict[str, object] = LUNCH, me: str = ME) -> dict:
    llm.cards.append(card)
    response = client.post(
        f"/api/students/{me}/errands", json={"text": "帮我从二食堂带份黄焖鸡到宿舍，十二点半前，3 分"}
    )
    assert response.status_code == 200, response.text
    return response.json()


def open_ask(client: TestClient, student: str, kind: str) -> dict:
    asks = [a for a in client.get("/api/asks", params={"student_id": student}).json() if a["kind"] == kind]
    assert asks, f"{student} 没有 {kind} 待办"
    return asks[0]


def approve(client: TestClient, ask: dict, **extra: object) -> dict:
    body = {"decision": "approve", "spend": True, "meet": True, **extra}
    response = client.post(f"/api/asks/{ask['id']}/answer", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_one_sentence_to_payout(client: TestClient, llm: ScriptedLLM) -> None:
    errand = say(client, llm)
    assert errand["status"] == "awaiting_owner"
    assert errand["card"]["fee"] == 3
    assert errand["frozen"] == 0  # 主人点头之前一分钱都不动

    approve(client, open_ask(client, ME, "confirm_card"))
    errand = client.get(f"/api/errands/{errand['id']}").json()
    # 模拟主人当场答应 → 发起方主人确认约定 → 模拟主人跑完腿 → 等发起方确认收货
    assert errand["status"] == "negotiating"
    assert errand["frozen"] == 3
    assert len([t for t in errand["tasks"] if t["round"] == 1]) == 3  # 一轮只问三个人

    approve(client, open_ask(client, ME, "confirm_terms"))
    errand = client.get(f"/api/errands/{errand['id']}").json()
    assert errand["status"] == "delivered"
    helper = errand["helper_id"]
    before = client.get(f"/api/students/{helper}").json()["points"]

    approve(client, open_ask(client, ME, "confirm_delivery"))
    errand = client.get(f"/api/errands/{errand['id']}").json()
    assert errand["status"] == "completed"
    assert errand["frozen"] == 0
    assert client.get(f"/api/students/{helper}").json()["points"] == before + errand["terms"]["fee"]
    assert client.get(f"/api/students/{ME}").json()["points"] == 100 - errand["terms"]["fee"]
    board = client.get("/api/board").json()["stats"]
    assert board["ledger_balanced"] is True
    kinds = [m["kind"] for m in errand["messages"] if m["task_id"] == errand["task_id"]]
    assert kinds == [
        "errand.offer", "errand.asking", "errand.accept", "errand.confirm", "text",
        "errand.progress", "errand.progress", "errand.progress", "errand.receipt", "text",
    ]  # fmt: skip


def test_owner_must_tick_both_boxes(client: TestClient, llm: ScriptedLLM) -> None:
    say(client, llm)
    ask = open_ask(client, ME, "confirm_card")
    response = client.post(f"/api/asks/{ask['id']}/answer", json={"decision": "approve", "spend": True})
    assert response.status_code == 422
    assert client.get(f"/api/students/{ME}").json()["points"] == 100


def test_decline_card_moves_no_points(client: TestClient, llm: ScriptedLLM) -> None:
    errand = say(client, llm)
    client.post(
        f"/api/asks/{open_ask(client, ME, 'confirm_card')['id']}/answer", json={"decision": "decline"}
    )
    errand = client.get(f"/api/errands/{errand['id']}").json()
    assert errand["status"] == "cancelled"
    assert errand["messages"] == []  # 一条消息都没发出去


def test_nobody_free_refunds(client: TestClient, llm: ScriptedLLM) -> None:
    client.post("/api/clock", json={"time": "03:10"})
    errand = say(client, llm, {**LUNCH, "deadline": "04:00"})
    approve(client, open_ask(client, ME, "confirm_card"))
    errand = client.get(f"/api/errands/{errand['id']}").json()
    assert errand["status"] == "failed"
    assert errand["frozen"] == 0
    assert len(errand["tasks"]) == 12  # 四轮、每轮三人，问完就停，不会把全校问一遍
    assert client.get(f"/api/students/{ME}").json()["points"] == 100


def test_cancel_before_deal_refunds(client: TestClient, llm: ScriptedLLM) -> None:
    errand = say(client, llm)
    approve(client, open_ask(client, ME, "confirm_card"))
    response = client.post(f"/api/errands/{errand['id']}/cancel", json={"student_id": ME})
    assert response.json()["status"] == "cancelled"
    assert client.get(f"/api/students/{ME}").json()["points"] == 100
    assert client.get("/api/asks", params={"student_id": ME}).json() == []


def test_llm_cannot_change_numbers(client: TestClient, llm: ScriptedLLM) -> None:
    """大模型把价格说错了：这句话被弃用，改用固定句式，并如实标注。"""
    llm.lines.append("我把任务卡整理好啦，跑腿费 99 分，可以吗")
    errand = say(client, llm)
    ask = open_ask(client, ME, "confirm_card")
    assert "3 分" in ask["prompt"]
    assert "99" not in ask["prompt"]
    assert ask["provenance"]["source"] == "rule"
    assert "数字" in ask["provenance"]["fallback_reason"]
    assert errand["card"]["fee"] == 3


def test_not_an_errand(client: TestClient, llm: ScriptedLLM) -> None:
    llm.cards.append({"is_errand": False})
    response = client.post(f"/api/students/{ME}/errands", json={"text": "今天天气怎么样"})
    assert response.status_code == 422
