"""A2A 标准接口：一只外部豚豚只按协议文档走完一整单，回执离线验得过。"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from order11.testing import load_tool

external = load_tool("external_agent")
verifier = load_tool("verify_receipt")
Settle = Callable[..., None]


def _run(client: TestClient, settle: Settle) -> tuple[dict[str, Any], dict[str, Any]]:
    receipt = external.run(client, say=lambda _: None, tick=settle, limit=20)
    return receipt, receipt.pop("_jwks")


def test_third_party_completes_an_errand_and_receipt_verifies_offline(
    client: TestClient, settle: Settle
) -> None:
    receipt, jwks = _run(client, settle)
    results = verifier.verify(receipt, jwks)
    assert all(ok for ok, _ in results), [text for ok, text in results if not ok]
    custody = [(m["in"], m["custody"]) for m in receipt["mandates"]]
    assert custody == [
        ("errand.offer", "external"),  # 外部主人自己的钥匙
        ("errand.accept", "simulated"),  # 接单的是没人认领的虚构同学：平台的钥匙，如实标成模拟
        ("errand.confirm", "external"),
        ("errand.receipt", "external"),
    ]
    assert receipt["paid"] == receipt["terms"]["fee"] + receipt["spent"]
    stats = client.get("/api/board").json()["stats"]
    assert stats["ledger_balanced"] is True
    assert stats["points_frozen"] == 0


def test_any_change_to_the_receipt_fails_verification(client: TestClient, settle: Settle) -> None:
    receipt, jwks = _run(client, settle)

    def broken(change: Callable[[dict[str, Any]], None]) -> list[str]:
        forged = copy.deepcopy(receipt)
        change(forged)
        return [text for ok, text in verifier.verify(forged, jwks) if not ok]

    def raise_price(r: dict[str, Any]) -> None:
        r["terms"]["fee"] += 5
        r["paid"] += 5

    def swap_key(r: dict[str, Any]) -> None:
        # 换成攻击者自己的钥匙重新签一份“确认收货”：签名本身有效，但钥匙不是登记在这位主人名下的
        owner = external.Owner()
        old = r["mandates"][-1]
        signed = external.json.loads(old["signingInput"])
        r["mandates"][-1] = {
            **owner.consent(
                old["owner"], signed["errandId"], "receipt", ["spend"], signed["amount"], signed["subject"]
            ),
            "in": "errand.receipt",
        }

    assert any("平台签名" in text for text in broken(raise_price))
    assert any("指纹" in text for text in broken(raise_price))
    assert any("登记在这位主人名下" in text for text in broken(swap_key))
    assert any("平台签名" in text for text in broken(lambda r: r.update(settledBy="人工处理")))
    # 换一把别人的平台公钥：什么都验不过
    other = {"keys": [{**external.Owner().jwk, "kid": jwks["keys"][0]["kid"]}]}
    assert not all(ok for ok, _ in verifier.verify(receipt, other))
