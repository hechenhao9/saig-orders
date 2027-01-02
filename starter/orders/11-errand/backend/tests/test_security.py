"""页面接口的防线：谁能看什么、谁能替谁拿主意、钥匙能不能被顶掉。

第一轮评审里这几条全是通的：随便谁都能替任何同学回答待办、换掉他的钥匙、看到他的底线。
现在每一条都有测试盯着。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11 import mandate
from order11.routes import rotation_body
from order11.runtime import Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM

from saigkit.db import utcnow

SAID = "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"
Settle = Callable[..., None]
PUBLIC = {
    ("get", "/api/world"),
    ("get", "/api/board"),
    ("get", "/api/events"),  # 不带票只能听全校看板
    ("get", "/api/students/{student_id}/keys"),
    ("post", "/api/students/{student_id}/claim"),
    ("post", "/api/external/register"),
    ("get", "/api/health"),
    ("get", "/api/ai/status"),  # 模板自带：大模型配没配、用的哪个模型
    ("get", "/api/ai/calls"),  # 模板自带：调用统计（次数、耗时、用途），不含提示词和回答
}


def say(me: Phone, llm: ScriptedLLM, text: str = SAID, **card: object) -> dict[str, Any]:
    llm.cards.append({**LUNCH, **card})
    return dict(me.post("/api/me/errands", {"text": text}))


def test_every_private_endpoint_needs_a_session(client: TestClient) -> None:
    """照着接口文档把 /api 下每一个接口不带凭据调一遍：除了明确公开的那几个，全部 401。"""
    paths = client.get("/openapi.json").json()["paths"]
    checked = 0
    for path, methods in paths.items():
        if not path.startswith("/api/"):
            continue
        for method in methods:
            if (method, path) in PUBLIC:
                continue
            url = path.replace("{student_id}", "s05").replace("{errand_id}", "E1").replace("{ask_id}", "1")
            response = client.request(method, url, json={})
            # 运营入口没设口令时根本不存在（404）；设了口令，同学的会话也进不去（另有测试）
            expected = 404 if path.startswith("/api/ops/") else 401
            assert response.status_code == expected, (method, path, response.status_code)
            checked += 1
    assert checked >= 14


def test_public_pages_carry_no_private_words(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    say(me, llm, SAID + "，不要香菜，取餐号 A77", note="不要香菜")
    me.approve("confirm_card")
    settle()
    for url in ("/api/world", "/api/board", "/a2a/agents", "/api/students/s05/keys"):
        page = client.get(url).text
        for word in (
            "min_fee",
            "max_walk",
            '"points"',
            "香菜",
            "A77",
            "黄焖鸡",
            "raw_text",
            "claim_hash",
            "token",
        ):
            if (url, word) != ("/a2a/agents", "黄焖鸡"):  # 名片上的示例句里本来就有这道菜
                assert word not in page, (url, word)


def test_a_student_can_only_be_claimed_by_one_device(client: TestClient, me: Phone) -> None:
    second = client.post(f"/api/students/{me.student}/claim")
    assert second.status_code == 409
    assert client.get("/api/me", headers={"Authorization": "Bearer guess"}).status_code == 401
    assert client.post("/api/students/x000000/claim").status_code == 404
    history = client.get(f"/api/students/{me.student}/keys").json()
    assert [event["what"] for event in history] == ["claimed", "enrolled"]


def test_idle_claim_can_be_taken_over_but_pending_decisions_are_voided(
    client: TestClient, me: Phone, llm: ScriptedLLM, rt: Runtime, settle: Settle
) -> None:
    """认领的设备十分钟没动静，别人可以接手；但接手的人拿不到前一个人没答完的待办，钥匙也作废。"""
    say(me, llm)
    rt.claim_idle = 0
    rt._seen.clear()
    rt._started -= 1
    taken = Phone.claim(client, me.student)
    assert client.get("/api/me", headers=me.auth).status_code == 401  # 原来的凭据失效
    assert taken.get("/api/me/asks") == []
    assert taken.me()["key_id"] == ""
    whats = [event["what"] for event in client.get(f"/api/students/{me.student}/keys").json()]
    assert whats == ["claimed", "enrolled", "lapsed", "claimed"]


def test_nobody_else_can_touch_my_asks_errands_or_ledger(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, points: Callable[[str], int]
) -> None:
    errand = say(me, llm)
    ask = me.open_ask("confirm_card")
    other = Phone.claim(client, "s01")
    ok = {"decision": "approve", "spend": True, "meet": True}
    assert other.http.post(f"/api/asks/{ask['id']}/answer", json=ok, headers=other.auth).status_code == 404
    assert other.http.post(f"/api/asks/{ask['id']}/challenge", json=ok, headers=other.auth).status_code == 404
    assert other.http.get(f"/api/errands/{errand['id']}", headers=other.auth).status_code == 404
    assert other.http.post(f"/api/errands/{errand['id']}/cancel", headers=other.auth).status_code == 404
    body = {"stage": "delivered"}
    assert (
        other.http.post(f"/api/errands/{errand['id']}/progress", json=body, headers=other.auth).status_code
        == 404
    )
    assert other.get("/api/me/errands") == []
    assert [row["kind"] for row in other.get("/api/me/ledger")] == ["mint"]
    assert points(me.student) == 100
    assert me.errand(errand["id"])["status"] == "awaiting_owner"


def test_key_cannot_be_replaced_or_removed_without_the_old_key(client: TestClient, me: Phone) -> None:
    """登记过钥匙之后：拿着会话凭据也换不掉它，必须旧钥匙签字。"""
    attacker_key = mandate.new_private_key()
    new_jwk = mandate.public_jwk(attacker_key)
    assert me.http.put("/api/me/key", json={"jwk": new_jwk}, headers=me.auth).status_code == 403
    assert me.http.put("/api/me/key", json={"jwk": None}, headers=me.auth).status_code == 403
    text = rotation_body(me.student, mandate.key_id(new_jwk), utcnow())
    forged = {"jwk": new_jwk, "signing_input": text, "signature": mandate.sign(attacker_key, text)}
    assert me.http.put("/api/me/key", json=forged, headers=me.auth).status_code == 403  # 新钥匙自己签的不算
    assert me.me()["key_id"] == mandate.key_id(mandate.public_jwk(me.key))

    rotated = me.put(
        "/api/me/key", {"jwk": new_jwk, "signing_input": text, "signature": mandate.sign(me.key, text)}
    )
    assert rotated["key_id"] == mandate.key_id(new_jwk)
    whats = [event["what"] for event in client.get(f"/api/students/{me.student}/keys").json()]
    assert whats == ["claimed", "enrolled", "rotated"]


FORGERIES = ["none", "garbage", "other_key", "amount", "subject", "other_errand", "step", "old_time", "owner"]


@pytest.mark.parametrize("how", FORGERIES)
def test_forged_device_consent_is_refused(
    me: Phone, llm: ScriptedLLM, points: Callable[[str], int], how: str
) -> None:
    """登记了钥匙的主人：同意必须带这台手机对“这一单、这一步、这个金额、这份内容”的签名，差一点都不行。"""
    say(me, llm)
    ask = me.open_ask("confirm_card")
    ok = {"decision": "approve", "spend": True, "meet": True}
    text = me.post(f"/api/asks/{ask['id']}/challenge", ok)["signing_input"]
    swaps = {
        "amount": ('"amount":3', '"amount":1'),
        "subject": ('"subject":"', '"subject":"0'),
        "other_errand": ('"errandId":"E', '"errandId":"F'),
        "step": ('"kind":"offer"', '"kind":"receipt"'),
        "old_time": ('"at":"20', '"at":"19'),
        "owner": (f'"owner":"{me.student}"', '"owner":"s01"'),
    }
    if how == "none":
        body = dict(ok)
    elif how == "garbage":
        body = {**ok, "signing_input": text, "signature": "A" * 86}
    elif how == "other_key":
        body = {**ok, "signing_input": text, "signature": mandate.sign(mandate.new_private_key(), text)}
    else:
        forged = text.replace(*swaps[how])
        assert forged != text
        body = {
            **ok,
            "signing_input": forged,
            "signature": mandate.sign(me.key, forged),
        }  # 签名是真的，内容不是这条待办
    me.post(f"/api/asks/{ask['id']}/answer", body, expect=403)
    assert points(me.student) == 100


def test_signature_for_one_card_does_not_cover_an_edited_card(me: Phone, llm: ScriptedLLM) -> None:
    """拿到的是 3 分那张卡的授权原文，交上去的却是 30 分的卡：签名对不上，拒绝。"""
    errand = say(me, llm)
    ask = me.open_ask("confirm_card")
    ok = {"decision": "approve", "spend": True, "meet": True}
    text = me.post(f"/api/asks/{ask['id']}/challenge", ok)["signing_input"]
    bigger = {
        **ok,
        "card": {**errand["card"], "fee": 30},
        "signing_input": text,
        "signature": mandate.sign(me.key, text),
    }
    me.post(f"/api/asks/{ask['id']}/answer", bigger, expect=403)


def test_without_a_device_key_consent_is_witnessed_and_labelled(
    client: TestClient, llm: ScriptedLLM, settle: Settle
) -> None:
    """设备不支持本机签名的真人：同意由平台见证，如实标成 witnessed，不冒充主人自己的签名。"""
    plain = Phone.claim(client, "s05")
    say(plain, llm)
    answered = plain.approve("confirm_card")
    assert answered["answer"]["mandate"]["custody"] == "witnessed"
    assert (
        answered["answer"]["mandate"]["kid"] == client.get("/.well-known/jwks.json").json()["keys"][0]["kid"]
    )


def test_the_system_never_says_yes_for_a_claimed_student(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, rules: Callable[..., None], rt: Runtime
) -> None:
    """被认领的同学不回话：系统只会在超时后替他说“不接”，一次也不会替他说“好”、替他签字。"""
    helper = Phone.claim(client, "s06")
    say(me, llm)
    me.approve("confirm_card")
    settle(60)  # 模拟主人们早就答完了；唐果是真人，没回
    errand = me.get("/api/me/errands")[0]
    mine = [t for t in errand["tasks"] if t["agent_id"] == "s06"]
    if not mine:
        pytest.skip("这一轮没问到唐果")
    ask = helper.open_ask("accept_offer")
    assert ask["answer"] is None
    settle(200)  # 过了主人回话的时限
    answered = next(a for a in helper.get("/api/me/asks", open_only=False) if a["id"] == ask["id"])
    assert answered["answered_by"] == "timeout"
    assert answered["answer"]["decision"] == "decline"
    assert "mandate" not in answered["answer"]


def test_claimed_requester_is_never_auto_confirmed(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, points: Callable[[str], int]
) -> None:
    """发起方是真人：对方答应之后他一直不确认约定，到时限按“不同意”处理；成交和放款都不会替他点。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    assert me.errand(errand["id"])["status"] == "negotiating"
    settle(400)  # 发起方确认约定的时限是五分钟
    errand = me.errand(errand["id"])
    assert errand["helper_id"] is None
    assert errand["status"] in ("dispatching", "negotiating", "failed")
    by = {(a["kind"], a["answered_by"]) for a in errand["asks"]}
    assert ("confirm_terms", "timeout") in by
    assert ("confirm_terms", "simulated") not in by


def test_events_ticket_works_once(client: TestClient, me: Phone, rt: Runtime) -> None:
    ticket = me.post("/api/me/events-ticket")["ticket"]
    assert rt.redeem_ticket(ticket) == me.student
    assert rt.redeem_ticket(ticket) is None
    assert client.get("/api/events", params={"ticket": ticket}).status_code == 401


def test_clock_moves_only_when_nobody_is_on_the_way(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, points: Callable[[str], int]
) -> None:
    """演示时钟是全校共用的。还没成交的单（任务卡没确认、正在问人）先撤回退积分再拨；
    已经约好、有人在路上的单不能动，这时不让拨，并说清是谁的单挡着。

    第二轮评审里，一张没人管的挂单让“拨到饭点”整晚失效，页面还不说原因。
    """
    me.post("/api/clock", {"time": "12:00"})
    draft = say(me, llm)
    me.post("/api/clock", {"time": "11:40"})  # 没确认的任务卡：收起，时间照拨
    assert me.errand(draft["id"])["status"] == "cancelled"
    assert "校园时间被调整" in me.errand(draft["id"])["closed_reason"]

    asking = say(me, llm)
    me.approve("confirm_card")
    assert points(me.student) == 97
    me.post("/api/clock", {"time": "11:45"})  # 正在问人的单：撤回，积分退回
    assert me.errand(asking["id"])["status"] == "cancelled"
    assert points(me.student) == 100

    agreed = say(me, llm)
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    refused = me.http.post("/api/clock", json={"time": "23:00"}, headers=me.auth)
    assert refused.status_code == 409
    assert "沈星河的单" in refused.json()["message"]
    assert "正在办" in refused.json()["message"]
    assert me.errand(agreed["id"])["status"] == "in_progress"


def test_the_demo_clock_survives_a_restart(client: TestClient, me: Phone, rt: Runtime) -> None:
    """拨过的校园时间记在数据库里：进程重启后还是拨过的钟点，不会悄悄变回真实时间。"""
    me.post("/api/clock", {"time": "11:40"})
    offset = rt.offset
    rt.offset, rt.demo_clock = rt.offset * 0, False  # 模拟重启：内存里的没了
    with rt.factory() as session:
        rt._load_clock(session)
    assert (rt.offset, rt.demo_clock) == (offset, True)
    me.post("/api/clock", {"time": None})
    with rt.factory() as session:
        rt._load_clock(session)
    assert rt.demo_clock is False


def test_audit_timestamps_ignore_the_demo_clock(me: Phone, llm: ScriptedLLM, rt: Runtime) -> None:
    """校园时间拨到了 11:40，但记录和签名用的是真实时间：演示时钟改不了“什么时候发生的”。"""
    errand = say(me, llm)
    answered = me.approve("confirm_card")
    real = utcnow()
    for stamp in (errand["created_at"], answered["answered_at"]):
        assert abs((real - _parse(stamp)).total_seconds()) < 120
    assert f'"at":"{real:%Y-%m-%d}' in answered["answer"]["mandate"]["signing_input"]


def _parse(stamp: str) -> Any:
    from datetime import datetime

    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def test_external_registration_is_rate_limited_and_capped(client: TestClient) -> None:
    codes = [
        client.post("/api/external/register", json={"name": f"小号{n}", "dorm": "西1舍"}).status_code
        for n in range(7)
    ]
    assert codes == [200] * 5 + [429] * 2
    stats = client.get("/api/board").json()["stats"]
    assert stats["points_minted"] == stats["points_in_wallets"]  # 发出去的每一分都有“发放”流水
    assert stats["ledger_balanced"] is True


def test_names_with_contact_info_are_refused_at_registration(client: TestClient) -> None:
    response = client.post("/api/external/register", json={"name": "加我vx abc", "dorm": "西1舍"})
    assert response.status_code == 422
