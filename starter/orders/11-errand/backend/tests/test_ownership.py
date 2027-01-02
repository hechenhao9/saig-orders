"""“这个身份是谁的”：恢复码、接手、交还，以及回执怎么记下签名那一刻的钥匙。

第二轮评审里，行家和真实用户各自指出了同一个洞的两面：
- 手机锁屏十分钟，别人点一下就成了我，看得到我的积分，还能替我把在办的单确认收货、放款；
- 登记过本机钥匙也没用：把身份交还再认领，钥匙就被清掉，之后以“平台见证”点头照样放款。
现在：有单在办的时候，没有恢复码谁也接不了手；登记过钥匙的，交还要那把钥匙签字；
主人自己换设备用恢复码，马上回来，这件事会写进之后每一张回执。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11 import mandate
from order11.routes import release_body
from order11.runtime import Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM, load_tool

from saigkit.db import utcnow

SAID = "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"
Settle = Callable[..., None]
verifier = load_tool("verify_receipt")


def say(me: Phone, llm: ScriptedLLM) -> dict[str, Any]:
    llm.cards.append(dict(LUNCH))
    return dict(me.post("/api/me/errands", {"text": SAID}))


def _go_idle(rt: Runtime) -> None:
    """让所有设备都“十分钟没动静”。"""
    rt.claim_idle = 0
    rt._seen.clear()
    rt._started -= 1


def _claim(client: TestClient, student: str, recovery: str = "") -> Any:
    return client.post(f"/api/students/{student}/claim", json={"recovery": recovery})


def test_claiming_gives_a_recovery_code_once_and_it_brings_the_owner_straight_back(
    client: TestClient, me: Phone, llm: ScriptedLLM
) -> None:
    """换了手机、清了浏览器：凭恢复码马上回到自己的身份，不用等十分钟；待办原样还在，旧设备的凭据作废。"""
    assert (len(me.recovery), me.recovery[4]) == (9, "-")
    assert me.recovery not in client.get("/api/me", headers=me.auth).text  # 只在认领那一次给
    say(me, llm)
    assert _claim(client, me.student).status_code == 409  # 没有恢复码：设备还在线，接不了手
    assert _claim(client, me.student, "AAAA-BBBB").status_code == 403
    back = Phone.claim(client, me.student, recovery=me.recovery.lower())  # 大小写都认
    assert client.get("/api/me", headers=me.auth).status_code == 401
    assert [ask["kind"] for ask in back.get("/api/me/asks")] == ["confirm_card"]  # 自己的待办还在
    assert back.me()["key_id"] == ""  # 旧设备的钥匙作废：新设备没有那把私钥
    whats = [event["what"] for event in client.get(f"/api/students/{me.student}/keys").json()]
    assert whats == ["claimed", "enrolled", "recovered"]
    assert _claim(client, me.student, me.recovery).status_code == 403  # 旧恢复码用过一次就换了
    assert back.recovery != me.recovery


def test_nobody_takes_over_a_seat_that_has_an_errand_in_flight(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, rt: Runtime, points: Callable[[str], int]
) -> None:
    """行家的攻击路径：发起方用本机钥匙发单、确认约定，然后手机放兜里。另一台设备等十分钟接手，
    以“平台见证”确认收货，把积分放出去。现在这一步接不了手；到点按签过字的约定自动放款，不经过任何新设备。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    assert me.errand(errand["id"])["status"] == "delivered"
    _go_idle(rt)
    refused = _claim(client, me.student)
    assert refused.status_code == 409
    assert "还有 1 张单在办" in refused.json()["message"]
    assert client.get("/api/me", headers=me.auth).status_code == 200  # 原主人的凭据没有被顶掉
    helper = me.errand(errand["id"])["helper_id"]
    assert points(helper) == 100  # 没有人能替他点“确认收货”
    # 主人自己带着恢复码回来可以：这是同一个人
    back = Phone.claim(client, me.student, recovery=me.recovery)
    back.approve("confirm_delivery")
    settle()
    done = back.errand(errand["id"])
    assert done["status"] == "completed"
    custody = {m["in"]: m["custody"] for m in done["receipt"]["mandates"]}
    assert custody == {
        "errand.offer": "device",
        "errand.accept": "simulated",
        "errand.confirm": "device",
        "errand.receipt": "witnessed",  # 换设备之后的同意，如实标成平台见证
    }
    results = verifier.verify(done["receipt"], client.get("/.well-known/jwks.json").json())
    assert all(ok for ok, _ in results), [text for ok, text in results if not ok]
    assert any("用恢复码换了设备" in text for _, text in results)  # 验证的人看得到中途换过设备


def test_a_seat_with_nothing_in_flight_lapses_and_the_old_device_can_see_why(
    client: TestClient, me: Phone, rt: Runtime
) -> None:
    """没有单在办的身份，十分钟没动静可以被别人认领（比赛演示要能轮着用）。原设备再打开时，公开记录里写着发生了什么。"""
    _go_idle(rt)
    other = Phone.claim(client, me.student)
    assert client.get("/api/me", headers=me.auth).status_code == 401
    whats = [event["what"] for event in client.get(f"/api/students/{me.student}/keys").json()]
    assert whats == ["claimed", "enrolled", "lapsed", "claimed"]
    assert _claim(client, me.student, me.recovery).status_code == 403  # 旧恢复码随着收回一起作废
    assert other.me()["points"] == 100


def test_release_is_refused_mid_errand_and_needs_the_device_key(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """行家的另一条路：交还再认领，把钥匙清掉。现在有单在办不能交还；没单在办时，登记过钥匙的要钥匙签字。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    assert me.post("/api/me/release", expect=409)["message"].startswith("你名下还有 1 张单在办")
    me.post(f"/api/errands/{errand['id']}/cancel")
    unsigned = me.http.post("/api/me/release", headers=me.auth)
    assert unsigned.status_code == 403  # 只有会话凭据、没有钥匙的人交还不了
    text = release_body(me.student, utcnow())
    me.post("/api/me/release", {"signing_input": text, "signature": mandate.sign(me.key, text)})
    assert client.get("/api/me", headers=me.auth).status_code == 401
    whats = [event["what"] for event in client.get(f"/api/students/{me.student}/keys").json()]
    assert whats[-1] == "released"


def test_one_source_cannot_hoard_seats(client: TestClient, rt: Runtime) -> None:
    """工程师的评审：认领不限次数，一个循环就能把 24 位同学全占掉。现在同一个来源限速，也限同时占着的个数。"""
    rt.claims_held, rt.claim_per_minute = 3, 5
    codes = [_claim(client, f"s{n:02d}").status_code for n in range(1, 8)]
    assert codes == [200, 200, 200, 429, 429, 429, 429]
    rt.claims.clear()
    assert "占着 3 位同学" in _claim(client, "s10").json()["message"]


def test_a_receipt_stays_valid_after_the_owner_changes_keys_later(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """工程师的评审：回执里的主人钥匙取的是出回执那一刻的，主人之后换了钥匙，一张真回执就验不过了。
    现在回执里签进了钥匙更换记录，验的是“签名那一刻登记的是哪一把”。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    me.approve("confirm_delivery")
    settle()
    receipt = me.errand(errand["id"])["receipt"]
    jwks = client.get("/.well-known/jwks.json").json()
    assert "ownerKeys" not in receipt
    assert [event["what"] for event in receipt["keyEvents"][me.student]] == ["claimed", "enrolled"]
    assert all(ok for ok, _ in verifier.verify(receipt, jwks))

    # 回执里的授权书如果是另一把钥匙签的（哪怕签名本身有效），对不上当时登记的钥匙，验不过
    other = mandate.new_private_key()
    forged = {**receipt, "mandates": [dict(m) for m in receipt["mandates"]]}
    first = forged["mandates"][0]
    first["jwk"] = mandate.public_jwk(other)
    first["signature"] = mandate.sign(other, first["signingInput"])
    failed = [text for ok, text in verifier.verify(forged, jwks) if not ok]
    assert any("签名那一刻" in text for text in failed)


@pytest.mark.parametrize(
    ("events", "at", "expected"),
    [
        ([("10:00:00", "enrolled", "A")], "10:05:00", {"A"}),
        ([("10:00:00", "enrolled", "A")], "09:59:00", {"A"}),  # 取原文之后五分钟内登记的也算
        ([("10:00:00", "enrolled", "A")], "09:50:00", set()),
        ([("10:00:00", "enrolled", "A"), ("10:11:00", "rotated", "B")], "10:05:00", {"A"}),
        ([("10:00:00", "enrolled", "A"), ("10:10:00", "rotated", "B")], "10:20:00", {"B"}),
        ([("10:00:00", "enrolled", "A"), ("10:10:00", "recovered", "")], "10:20:00", set()),
        (
            [("10:00:00", "enrolled", "A"), ("10:10:00", "lapsed", ""), ("10:11:00", "claimed", "")],
            "10:30:00",
            set(),
        ),
    ],
)
def test_which_key_was_registered_at_signing_time(
    events: list[tuple[str, str, str]], at: str, expected: set[str]
) -> None:
    rows = [{"at": f"2027-01-02T{t}Z", "what": what, "keyId": key} for t, what, key in events]
    assert verifier.keys_around(rows, f"2027-01-02T{at}Z") == expected
