"""一整单从一句话走到放款，以及几条岔路。"我"是认领了沈星河并登记了本机钥匙的一台手机。"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11.runtime import Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM, load_tool

SAID = "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"
Settle = Callable[..., None]


def say(me: Phone, llm: ScriptedLLM, card: dict[str, object] = LUNCH, text: str = SAID) -> dict[str, Any]:
    llm.cards.append(card)
    return dict(me.post("/api/me/errands", {"text": text}))


def test_one_sentence_to_payout(me: Phone, llm: ScriptedLLM, settle: Settle, client: TestClient) -> None:
    errand = say(me, llm)
    assert errand["status"] == "awaiting_owner"
    assert errand["card"] == {
        "item": "黄焖鸡米饭", "pickup": "二食堂", "dropoff": "东3舍", "deadline": "12:30",
        "fee": 3, "goods": 0, "note": "",
    }  # fmt: skip
    assert errand["guessed"] == []  # “宿舍”就是我自己的宿舍，不算猜的
    assert errand["frozen"] == 0  # 主人点头之前一分钱都不动

    me.approve("confirm_card")
    settle()
    errand = me.errand(errand["id"])
    # 模拟主人答应 → 发起方主人确认约定 → 模拟主人跑完腿 → 等发起方确认收货
    assert errand["status"] == "negotiating"
    assert errand["frozen"] == 3
    assert len([t for t in errand["tasks"] if t["round"] == 1]) == 3  # 一轮只问三个人

    me.approve("confirm_terms")
    settle()
    errand = me.errand(errand["id"])
    assert errand["status"] == "delivered"
    helper = errand["helper_id"]

    me.approve("confirm_delivery")
    settle()
    errand = me.errand(errand["id"])
    assert errand["status"] == "completed"
    assert errand["frozen"] == 0
    assert me.me()["points"] == 100 - 3
    assert [(row["kind"], row["amount"], row["escrow"]) for row in reversed(me.get("/api/me/ledger"))] == [
        ("mint", 100, 0),
        ("freeze", -3, 3),
        ("paid", 0, 0),  # 担保账户里的 3 分记在对方的“收入”那一行上
    ]
    stats = client.get("/api/board").json()["stats"]
    assert stats["ledger_balanced"] is True
    assert stats["points_in_wallets"] == stats["points_minted"]  # 没有冻结中的，钱全在钱包里
    assert stats["mandates"]["device"] == 3  # 我点的三次头，都是这台手机签的
    kinds = [m["kind"] for m in errand["messages"] if m["task_id"] == errand["task_id"]]
    assert kinds[:4] == ["errand.offer", "errand.asking", "errand.accept", "errand.confirm"]
    receipt = errand["receipt"]  # 页面拿它在浏览器里验证：和命令行工具验的是同一份
    assert (receipt["paid"], receipt["from"], receipt["to"]) == (3, "s05", helper)
    jwks = client.get("/.well-known/jwks.json").json()
    assert all(ok for ok, _ in load_tool("verify_receipt").verify(receipt, jwks))
    assert kinds.count("errand.progress") == 3
    assert "errand.receipt" in kinds
    del helper


def test_owner_must_tick_both_boxes(me: Phone, llm: ScriptedLLM) -> None:
    say(me, llm)
    me.answer(me.open_ask("confirm_card"), {"decision": "approve", "spend": True}, expect=422)
    assert me.me()["points"] == 100


def test_decline_card_moves_no_points(me: Phone, llm: ScriptedLLM, settle: Settle) -> None:
    errand = say(me, llm)
    me.decline("confirm_card")
    settle()
    errand = me.errand(errand["id"])
    assert errand["status"] == "cancelled"
    assert errand["messages"] == []  # 一条消息都没发出去
    assert me.me()["points"] == 100


def test_owner_can_edit_the_card_before_confirming(me: Phone, llm: ScriptedLLM, settle: Settle) -> None:
    """豚豚整理的任务卡主人可以改；签名签的是改过的那一版，发出去的也是。"""
    errand = say(me, llm)
    card = {**errand["card"], "item": "黄焖鸡米饭（微辣）", "fee": 5}
    me.approve("confirm_card", card=card)
    settle()
    errand = me.errand(errand["id"])
    assert errand["card"]["fee"] == 5
    assert errand["frozen"] == 5
    offers = [m for m in errand["messages"] if m["kind"] == "errand.offer"]
    assert all(m["wire"]["parts"][-1]["data"]["item"] == "黄焖鸡米饭（微辣）" for m in offers)


def test_cancel_before_deal_refunds(me: Phone, llm: ScriptedLLM, settle: Settle) -> None:
    errand = say(me, llm)
    me.approve("confirm_card")
    assert me.post(f"/api/errands/{errand['id']}/cancel")["status"] == "cancelled"
    settle()
    assert me.me()["points"] == 100
    assert me.get("/api/me/asks") == []
    kinds = [row["kind"] for row in me.get("/api/me/ledger")]
    assert kinds == ["refund", "freeze", "mint"]


def test_nobody_free_refunds(me: Phone, llm: ScriptedLLM, settle: Settle, rt: object) -> None:
    rt.set_clock("03:10")  # type: ignore[attr-defined]
    errand = say(
        me, llm, {**LUNCH, "deadline": "04:00"}, "帮我从二食堂带份黄焖鸡米饭到宿舍，四点前，跑腿费 3 分"
    )
    me.approve("confirm_card")
    settle(120)
    errand = me.errand(errand["id"])
    assert errand["status"] == "failed"
    assert errand["frozen"] == 0
    assert len(errand["tasks"]) == 12  # 四轮、每轮三人，问完就停，不会把全校问一遍
    assert me.me()["points"] == 100


def test_goods_money_is_escrowed_and_only_what_was_spent_is_paid(
    me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """饭钱谁垫：发起方把“最多垫多少”一起冻结；送到后按实际花的给，多冻的退回。"""
    errand = say(
        me,
        llm,
        {**LUNCH, "goods": 18},
        "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分，饭钱先垫最多 18 分",
    )
    assert errand["card"]["goods"] == 18
    me.approve("confirm_card")
    settle()
    assert me.errand(errand["id"])["frozen"] == 21
    me.approve("confirm_terms")
    settle()
    errand = me.errand(errand["id"])
    assert errand["status"] == "delivered"
    assert errand["spent"] == 18  # 模拟主人按上限报
    me.approve("confirm_delivery")
    settle()
    assert me.me()["points"] == 100 - 21


def test_public_board_shows_the_agreed_fee_after_a_counter_offer(
    me: Phone, llm: ScriptedLLM, settle: Settle, client: TestClient
) -> None:
    """还过价的单，公开看板上的跑腿费是双方约定的数，不是最初出的数。"""
    others = [
        Phone.claim(client, s["id"])
        for s in client.get("/api/world").json()["students"]
        if s["id"] != me.student
    ]
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    asked = next(phone for phone in others if phone.get("/api/me/asks"))
    asked.answer(asked.open_ask("accept_offer"), {"decision": "counter", "meet": True, "fee": 5})
    settle()
    me.approve("confirm_terms")
    settle()
    row = next(row for row in client.get("/api/board").json()["errands"] if row["id"] == errand["id"])
    assert row["fee"] == 5


def test_no_show_refunds_and_goes_on_the_helpers_record(
    me: Phone, llm: ScriptedLLM, settle: Settle, client: TestClient, rt: Runtime
) -> None:
    """接了单却没送到：过了约定时间 15 分钟，发起方可以撤单拿回全部积分，对方的口碑记一笔一星。"""
    rt.set_clock("11:40")
    others = [
        Phone.claim(client, s["id"])
        for s in client.get("/api/world").json()["students"]
        if s["id"] != me.student
    ]
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    helper = next(phone for phone in others if phone.get("/api/me/asks"))
    helper.approve("accept_offer")
    settle()
    me.approve("confirm_terms")
    settle()
    assert me.errand(errand["id"])["status"] == "in_progress"
    assert me.http.post(f"/api/errands/{errand['id']}/cancel", headers=me.auth).status_code == 409  # 还没超时
    rt.skew += timedelta(minutes=50 + 16)  # 11:40 下单、12:30 前送到，再过 15 分钟宽限
    assert me.post(f"/api/errands/{errand['id']}/cancel")["status"] == "failed"
    assert me.me()["points"] == 100
    assert rt.read(lambda e: e.reputation(helper.student)) == (1.0, 1)


def test_dispute_keeps_points_frozen(me: Phone, llm: ScriptedLLM, settle: Settle, client: TestClient) -> None:
    """对送达有异议：积分既不放给对方也不退回，等人工处理；看板上单独算一类。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    me.decline("confirm_delivery", dispute="not_received")
    settle()
    errand = me.errand(errand["id"])
    assert errand["status"] == "disputed"
    assert errand["frozen"] == 3
    assert client.get("/api/board").json()["stats"]["disputed"] == 1
    assert client.get("/api/board").json()["stats"]["ledger_balanced"] is True


@pytest.mark.parametrize(
    ("outcome", "mine", "status"), [("release", 97, "completed"), ("refund", 100, "failed")]
)
def test_operator_rules_on_a_dispute(
    me: Phone,
    llm: ScriptedLLM,
    settle: Settle,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
    mine: int,
    status: str,
) -> None:
    """人工处理：运营凭口令裁定，放款或退回；没设口令时这个入口不存在，口令不对进不来。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    me.decline("confirm_delivery", dispute="wrong_item")
    settle()
    assert client.get("/api/ops/disputes").status_code == 404
    monkeypatch.setenv("ERRAND_OPERATOR_TOKEN", "ops-secret")
    assert client.get("/api/ops/disputes").status_code == 401
    assert client.get("/api/ops/disputes", headers=me.auth).status_code == 401  # 同学的会话不是运营口令
    ops = {"Authorization": "Bearer ops-secret"}
    waiting = client.get("/api/ops/disputes", headers=ops).json()
    assert [(row["errand"], row["frozen"], row["reason"]) for row in waiting] == [
        (errand["id"], 3, "wrong_item")
    ]

    ruled = client.post(f"/api/ops/disputes/{errand['id']}", json={"outcome": outcome}, headers=ops)
    assert ruled.status_code == 200, ruled.text
    settle()
    after = me.errand(errand["id"])
    assert (after["status"], after["frozen"]) == (status, 0)
    assert "人工处理" in after["closed_reason"]
    assert me.me()["points"] == mine
    assert client.get("/api/board").json()["stats"]["ledger_balanced"] is True
    assert client.get("/api/ops/disputes", headers=ops).json() == []
    again = client.post(f"/api/ops/disputes/{errand['id']}", json={"outcome": outcome}, headers=ops)
    assert again.status_code == 409


def test_silence_after_delivery_releases_on_the_agreed_clause(
    me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """送达后发起方一直不理：到了约定里写明的时间自动放款（接单的人不会被白白拖着）。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    assert me.errand(errand["id"])["terms"]["auto_release_minutes"] == 30
    settle(31 * 60)
    errand = me.errand(errand["id"])
    assert errand["status"] == "completed"
    assert "自动放款" in errand["closed_reason"]


def test_llm_cannot_change_numbers(me: Phone, llm: ScriptedLLM, settle: Settle) -> None:
    """大模型把价格说错了：这句话被弃用，改用固定句式，并如实标注。"""
    llm.lines.append("我把任务卡整理好啦，跑腿费 99 分，可以吗")
    errand = say(me, llm)
    settle()
    ask = me.open_ask("confirm_card")
    assert "3 分" in ask["prompt"]
    assert "99" not in ask["prompt"]
    assert ask["provenance"]["source"] == "rule"
    assert "数字" in ask["provenance"]["fallback_reason"]
    assert errand["card"]["fee"] == 3


def test_not_an_errand(me: Phone, llm: ScriptedLLM) -> None:
    llm.cards.append({"is_errand": False})
    assert "不像" in me.post("/api/me/errands", {"text": "今天天气真好"}, expect=422)["message"]


def test_the_sample_the_page_tests_against_is_a_genuine_receipt() -> None:
    """页面测试用的样本回执（frontend/src/fixtures）得是后端验得过的真回执，字段也得和现在出的回执一样。"""
    path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "fixtures" / "receipt.json"
    sample = json.loads(path.read_text(encoding="utf-8"))
    assert all(ok for ok, _ in load_tool("verify_receipt").verify(sample["receipt"], sample["jwks"]))
    assert set(sample["receipt"]) == {
        "errandId", "card", "terms", "spent", "paid", "from", "to", "settledBy", "settledAt", "mandates",
        "ownerKeys", "signature",
    }  # fmt: skip
