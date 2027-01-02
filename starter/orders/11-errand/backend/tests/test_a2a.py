"""A2A 标准接口：一只外部豚豚只按协议文档走完一整单；以及各种不守规矩的请求。"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient

TOOLS = Path(__file__).resolve().parents[2] / "tools"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


external = _load("external_agent")
verifier = _load("verify_receipt")


def test_third_party_completes_an_errand_and_receipt_verifies_offline(client: TestClient) -> None:
    receipt = external.run(client, say=lambda _: None, wait=0)
    results = verifier.verify(receipt)
    assert all(ok for ok, _ in results), results
    custody = [m["custody"] for m in receipt["mandates"]]
    assert custody == ["device", "custodial", "device", "device"]  # 外部主人自己签；接单的模拟主人由本站代签
    assert client.get("/api/board").json()["stats"]["ledger_balanced"] is True


def test_tampered_receipt_fails_verification(client: TestClient) -> None:
    receipt = external.run(client, say=lambda _: None, wait=0)
    receipt["terms"]["fee"] += 5
    receipt["paid"] += 5
    assert not all(ok for ok, _ in verifier.verify(receipt))


@pytest.fixture
def outsider(client: TestClient) -> dict[str, Any]:
    owner = external.Owner()
    me = client.post(
        "/api/external/register", json={"name": "外校小白", "dorm": "西1舍", "jwk": owner.jwk}
    ).json()
    return {"owner": owner, "id": me["agent"], "auth": {"Authorization": f"Bearer {me['token']}"}}


def _offer(outsider: dict[str, Any], **change: Any) -> dict[str, Any]:
    card = {"item": "豆浆", "pickup": "一食堂", "dropoff": "西1舍", "deadline": "23:50", "fee": 4, "note": ""}
    subject = external.hashlib.sha256(external._canonical(card).encode()).hexdigest()[:16]
    consent = outsider["owner"].consent(outsider["id"], ["spend", "meet"], card["fee"], subject)
    data = {
        "type": "errand.offer",
        "errandId": f"X{uuid.uuid4().hex[:8]}",
        "requester": "小白",
        **card,
        "consent": consent,
    }
    return external._message("你好", {**data, **change})


def _reason(response: Any) -> str:
    error = response.json()["error"]
    assert error["details"][0]["domain"] == "a2a-protocol.org"
    return str(error["details"][0]["reason"])


def test_agent_card_follows_the_spec(client: TestClient) -> None:
    card = client.get("/a2a/s01/.well-known/agent-card.json").json()
    interface = card["supportedInterfaces"][0]
    assert interface["protocolBinding"] == "HTTP+JSON"
    assert interface["protocolVersion"] == "1.0"
    assert interface["tenant"] == "s01"
    extension = card["capabilities"]["extensions"][0]
    assert extension["required"] is True
    assert extension["params"]["ownerKey"]["crv"] == "P-256"
    assert "minFee" not in str(card)  # 名片上没有主人的底线


def test_needs_a_token(client: TestClient, outsider: dict[str, Any]) -> None:
    response = client.post("/a2a/s01/message:send", json=_offer(outsider))
    assert response.status_code == 401


def test_wrong_protocol_version(client: TestClient, outsider: dict[str, Any]) -> None:
    response = client.post(
        "/a2a/s01/message:send", json=_offer(outsider), headers={**outsider["auth"], "A2A-Version": "0.3"}
    )
    assert response.status_code == 400
    assert _reason(response) == "VERSION_NOT_SUPPORTED"


def test_fee_over_the_cap_is_rejected(client: TestClient, outsider: dict[str, Any]) -> None:
    response = client.post("/a2a/s01/message:send", json=_offer(outsider, fee=51), headers=outsider["auth"])
    assert response.status_code == 400
    assert _reason(response) == "INVALID_ARGUMENT"


def test_forged_mandate_is_rejected(client: TestClient, outsider: dict[str, Any]) -> None:
    """授权书签的是 4 分，消息里却写 9 分：签名对不上金额，拒绝，一分钱不冻结。"""
    response = client.post("/a2a/s01/message:send", json=_offer(outsider, fee=9), headers=outsider["auth"])
    assert response.status_code == 403
    assert _reason(response) == "MANDATE_INVALID"
    assert client.get(f"/api/students/{outsider['id']}").json()["points"] == 100


def test_duplicate_message_is_not_processed_twice(client: TestClient, outsider: dict[str, Any]) -> None:
    body = _offer(outsider)
    first = client.post("/a2a/s01/message:send", json=body, headers=outsider["auth"]).json()["task"]
    second = client.post("/a2a/s01/message:send", json=body, headers=outsider["auth"]).json()["task"]
    assert first["id"] == second["id"]
    assert client.get(f"/api/students/{outsider['id']}").json()["points"] == 96  # 只冻结了一次


def test_cannot_see_other_peoples_tasks(client: TestClient, outsider: dict[str, Any]) -> None:
    task = client.post("/a2a/s01/message:send", json=_offer(outsider), headers=outsider["auth"]).json()[
        "task"
    ]
    other = client.post("/api/external/register", json={"name": "路人", "dorm": "东1舍"}).json()
    response = client.get(
        f"/a2a/s01/tasks/{task['id']}", headers={"Authorization": f"Bearer {other['token']}"}
    )
    assert response.status_code == 404
    assert _reason(response) == "TASK_NOT_FOUND"


def test_confirming_different_terms_is_rejected(client: TestClient, outsider: dict[str, Any]) -> None:
    task = client.post("/a2a/s01/message:send", json=_offer(outsider), headers=outsider["auth"]).json()[
        "task"
    ]
    terms = external._payload(task)["terms"]
    confirm = {
        "type": "errand.confirm", "termsVersion": terms["version"], "termsHash": "0" * 16,
        "consent": outsider["owner"].consent(outsider["id"], ["spend", "meet"], terms["fee"], terms["hash"]),
    }  # fmt: skip
    response = client.post(
        "/a2a/s01/message:send", json=external._message("确认", confirm, task["id"]), headers=outsider["auth"]
    )
    assert response.status_code == 409
    assert _reason(response) == "TERMS_MISMATCH"


def test_list_and_cancel(client: TestClient, outsider: dict[str, Any]) -> None:
    task = client.post("/a2a/s01/message:send", json=_offer(outsider), headers=outsider["auth"]).json()[
        "task"
    ]
    listed = client.get("/a2a/s01/tasks", headers=outsider["auth"]).json()
    assert listed["totalSize"] == 1
    assert listed["tasks"][0]["id"] == task["id"]
    cancelled = client.post(f"/a2a/s01/tasks/{task['id']}:cancel", headers=outsider["auth"]).json()
    assert cancelled["status"]["state"] == "TASK_STATE_CANCELED"
    again = client.post(f"/a2a/s01/tasks/{task['id']}:cancel", headers=outsider["auth"])
    assert again.status_code == 409
    assert _reason(again) == "TASK_NOT_CANCELABLE"
