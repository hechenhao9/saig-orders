"""约好之后和没约成之后的事：捎话、退单、加价重发、一人不同时接两单、异议的说法，外部发起方怎么关单。

这些都来自第二轮评审里真实用户和行家指出的“走到一半没有出路”的地方。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11.runtime import Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM, load_tool

external = load_tool("external_agent")
SAID = "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"
Settle = Callable[..., None]
Points = Callable[[str], int]
CARD = {
    "item": "豆浆",
    "pickup": "一食堂",
    "dropoff": "西1舍",
    "deadline": "12:30",
    "fee": 4,
    "goods": 0,
    "note": "",
}


def say(me: Phone, llm: ScriptedLLM, **card: object) -> dict[str, Any]:
    llm.cards.append({**LUNCH, **card})
    return dict(me.post("/api/me/errands", {"text": SAID}))


def _everyone_else(client: TestClient, me: Phone) -> list[Phone]:
    students = client.get("/api/world").json()["students"]
    return [Phone.claim(client, s["id"]) for s in students if s["id"] != me.student]


def _deal_with_a_human(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> tuple[dict[str, Any], Phone, list[Phone]]:
    """发一单，由一位真人接下并约好。返回（互助单，接单人的手机，其他人的手机）。"""
    others = _everyone_else(client, me)
    errand = say(me, llm)
    me.approve("confirm_card")
    settle()
    helper = next(phone for phone in others if phone.get("/api/me/asks"))
    helper.approve("accept_offer")
    settle()
    me.approve("confirm_terms")
    settle()
    assert me.errand(errand["id"])["status"] == "in_progress"
    return errand, helper, others


def test_owners_can_pass_notes_after_the_deal_and_the_words_never_reach_the_model(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """真实用户的评审：约好之后双方没法说话，东西卖完了、想换一个，都没地方说。
    现在双方可以互相捎话：原话照转、标明不是 AI 写的，不交给大模型，也改不了约定。"""
    errand, helper, _ = _deal_with_a_human(client, me, llm, settle)
    before = me.errand(errand["id"])["terms"]
    helper.post(f"/api/errands/{errand['id']}/notes", {"text": "黄焖鸡卖完了，换成鸡排饭行吗 ZQX"})
    me.post(f"/api/errands/{errand['id']}/notes", {"text": "可以，不要辣"})
    settle()
    seen = me.errand(errand["id"])
    notes = [
        (m["sender_id"], m["text"], m["provenance"]["source"])
        for m in seen["messages"]
        if m["kind"] == "errand.note"
    ]
    assert notes == [
        (helper.student, "我主人说：黄焖鸡卖完了，换成鸡排饭行吗 ZQX", "rule"),
        (me.student, "我主人说：可以，不要辣", "rule"),
    ]
    assert helper.errand(errand["id"])["messages"][-1]["text"] == "我主人说：可以，不要辣"
    assert seen["terms"] == before  # 捎话改不了约定
    assert not any("ZQX" in text for text in llm.seen)  # 这句话没有交给大模型
    # 联系方式照样拦；没约好的单不能捎话
    assert helper.post(f"/api/errands/{errand['id']}/notes", {"text": "加我微信 abc12345"}, expect=422)
    other = say(me, llm)
    assert me.post(f"/api/errands/{other['id']}/notes", {"text": "在吗"}, expect=409)


def test_helper_can_back_out_before_pickup_and_the_errand_goes_on(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, rt: Runtime
) -> None:
    """接了单临时去不了：取到东西之前可以退，这一单接着问别人，积分还冻结着；退出的人留一条记录。"""
    errand, helper, others = _deal_with_a_human(client, me, llm, settle)
    helper.post(f"/api/errands/{errand['id']}/withdraw")
    settle()
    after = me.errand(errand["id"])
    assert (after["status"], after["helper_id"], after["frozen"]) == ("dispatching", None, 3)
    assert rt.read(lambda e: e.reputation(helper.student)) == (2.0, 1)
    asked_next = [phone for phone in others if phone is not helper and phone.get("/api/me/asks")]
    assert asked_next  # 下一轮已经问到别人了
    # 取到东西之后就不能退了
    asked_next[0].approve("accept_offer")
    settle()
    me.approve("confirm_terms")
    settle()
    asked_next[0].post(f"/api/errands/{errand['id']}/progress", {"stage": "picked_up"})
    assert asked_next[0].post(f"/api/errands/{errand['id']}/withdraw", expect=409)


def test_one_person_never_holds_two_errands(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """工程师的评审：同一位同学答应了两张单，两边都确认，他就同时接了两单。
    现在第一张一约好，他答应过的另一张自动作罢，那位发起人接着问别人。"""
    rival = Phone.claim(client, "s06")  # 唐果，和我同在东3舍
    helper = Phone.claim(client, "s01")  # 林小满
    mine = say(me, llm)
    me.approve("confirm_card")
    llm.cards.append(dict(LUNCH))
    theirs = rival.post("/api/me/errands", {"text": SAID})
    rival.approve("confirm_card")
    settle(3)
    asks = [ask for ask in helper.get("/api/me/asks") if ask["kind"] == "accept_offer"]
    assert {ask["errand_id"] for ask in asks} == {mine["id"], theirs["id"]}
    for ask in asks:
        helper.answer(ask, {"decision": "approve", "meet": True})
    settle(3)
    me.approve("confirm_terms")
    settle(3)
    assert me.errand(mine["id"])["helper_id"] == helper.student
    other = rival.errand(theirs["id"])
    assert other["helper_id"] is None
    assert not any(
        ask["kind"] == "confirm_terms" and ask["answer"] is None and ask["payload"]["helper"] == "s01"
        for ask in other["asks"]
    )
    said = [m["text"] for m in other["messages"] if m["sender_id"] == "s01"]
    assert any("刚接了另一单" in text for text in said)
    # 手上有单时，新来的询问也不会再问到他
    assert helper.get("/api/me/asks") == []


def test_nobody_took_it_says_why_and_offers_a_raise(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, rt: Runtime, points: Points
) -> None:
    """真实用户的评审：半夜发单，五分钟后只得到一句“没人接”，不知道为什么，也没有下一步。
    现在说明大致原因（多数人这个钟点不接单），并可以一键加价重发；重发照样要主人确认、签名。"""
    rt.set_clock("02:00")
    assert me.get("/api/me/home")["off_hours"] is True  # 发之前页面就能提醒
    errand = say(me, llm, deadline="03:00")
    me.approve("confirm_card")
    settle(120)
    failed = me.errand(errand["id"])
    assert failed["status"] == "failed"
    assert "这个钟点不接单" in failed["closed_reason"]
    assert failed["retry_fee"] == 5
    assert points(me.student) == 100
    again = me.post(f"/api/errands/{errand['id']}/retry", {"fee": 5})
    assert (again["status"], again["card"]["fee"], again["retry_of"]) == ("awaiting_owner", 5, errand["id"])
    assert points(me.student) == 100  # 重发的单还没确认，一分不动
    assert me.post(f"/api/errands/{errand['id']}/retry", {"fee": 3}, expect=422)  # 不是加价
    assert me.post(f"/api/errands/{again['id']}/retry", {"fee": 9}, expect=409)  # 没失败的单不能重发


def test_requester_timeout_is_reported_as_the_requesters_timeout(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle
) -> None:
    """评委的评审：发起方自己没在时限内确认约定，页面却说“没人能接，加一两分更容易成”。现在如实说。"""
    errand = say(me, llm)
    me.approve("confirm_card")
    for _ in range(4):
        settle(400)
    done = me.errand(errand["id"])
    assert done["status"] == "failed"
    assert len(done["tasks"]) <= 6  # 两次没确认就停下，不再去占别人的答应
    assert "你没有在 5 分钟内确认约定" in done["closed_reason"]
    assert "没人能接" not in done["closed_reason"]


def test_who_was_asked_is_labelled_as_it_was_then_not_as_it_is_now(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, rt: Runtime
) -> None:
    """评委的评审：模拟主人回绝之后才有人认领这位同学，那条回绝旁边却显示“真人在用”。现在记的是当时。"""
    rt.set_clock("02:00")
    errand = say(me, llm, deadline="03:00")
    me.approve("confirm_card")
    settle(30)
    asked = next(t for t in me.errand(errand["id"])["tasks"] if t["state"] == "TASK_STATE_REJECTED")
    assert asked["owner_kind"] == "simulated"
    Phone.claim(client, asked["agent_id"])
    again = next(t for t in me.errand(errand["id"])["tasks"] if t["id"] == asked["id"])
    assert again["owner_kind"] == "simulated"
    assert "verdict" not in again  # 对方为什么不接，发起方看不到


@pytest.mark.parametrize(
    ("reason", "said"),
    [("not_received", "还没收到东西"), ("wrong_item", "收到的东西不对"), ("other", "这一单有问题")],
)
def test_dispute_tells_the_helper_what_was_actually_chosen(
    client: TestClient,
    me: Phone,
    llm: ScriptedLLM,
    settle: Settle,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    said: str,
) -> None:
    """真实用户的评审：选的是“东西不对”，对方看到的却是“还没收到”。现在按选的理由说，还能补一句话给人工看。"""
    errand, helper, _ = _deal_with_a_human(client, me, llm, settle)
    for stage in ("picked_up", "on_the_way", "delivered"):
        helper.post(f"/api/errands/{errand['id']}/progress", {"stage": stage})
    me.decline("confirm_delivery", dispute=reason, comment="少了一份汤")
    settle()
    told = [m["text"] for m in helper.errand(errand["id"])["messages"] if m["kind"] == "errand.dispute"]
    assert told == [f"我主人说{said}，这一单先停在这里，等人工处理"]
    assert me.errand(errand["id"])["dispute_note"] == f"发起方说{said}：少了一份汤"
    monkeypatch.setenv("ERRAND_OPERATOR_TOKEN", "ops-secret")
    waiting = client.get("/api/ops/disputes", headers={"Authorization": "Bearer ops-secret"}).json()
    assert waiting[0]["note"].endswith("少了一份汤")


# ── 外部发起方 ────────────────────────────────────────────────────────────


@pytest.fixture
def outsider(client: TestClient) -> Any:
    return external.Session(client)


def _send(client: TestClient, who: Any, tenant: str, data: dict[str, Any], **message: Any) -> Any:
    body = external.message("你好", data, **message)
    return client.post(f"/a2a/{tenant}/message:send", json=body, headers=who.auth)


def test_external_requester_can_close_after_everyone_declined(
    client: TestClient, outsider: Any, settle: Settle, points: Points, rules: Any
) -> None:
    """行家的评审：问到的豚豚都回绝之后，任务全是终态，errand.close 发不进去，积分一直冻到最晚时间。
    现在可以不带 taskId、按互助单编号关单。"""
    rules("s01", min_fee=50)
    offer = outsider.offer("Xclose01", CARD)
    assert _send(client, outsider, "s01", offer).status_code == 200
    settle()
    assert points(outsider.id) == 96
    closed = _send(client, outsider, "s01", {"type": "errand.close"}, context_id="Xclose01")
    assert closed.status_code == 200, closed.text
    assert closed.json()["task"]["status"]["state"] == "TASK_STATE_CANCELED"
    assert points(outsider.id) == 100
    # 别人的单、没问过的豚豚、已经结束的单：都关不了
    assert _send(client, outsider, "s02", {"type": "errand.close"}, context_id="Xclose01").status_code in (
        404,
        409,
    )
    stranger = external.Session(client, name="路人")
    assert _send(client, stranger, "s01", {"type": "errand.close"}, context_id="Xclose01").status_code == 404


def test_an_abandoned_external_errand_is_wound_up_by_the_platform(
    client: TestClient, outsider: Any, settle: Settle, points: Points, rules: Any, rt: Runtime
) -> None:
    """评委的评审：外部脚本出错退出，留下一张“正在问人”的单，冻着积分挂到深夜。
    现在问过的都回绝之后，对方两分钟不再问人也不关单，平台替它收场。"""
    rules("s01", min_fee=50)
    assert _send(client, outsider, "s01", outsider.offer("Xgone001", CARD)).status_code == 200
    settle(30)
    assert points(outsider.id) == 96
    settle(200)
    assert points(outsider.id) == 100
    row = next(r for r in client.get("/api/board").json()["errands"] if r["id"] == "Xgone001")
    assert row["status"] == "failed"


def test_external_requester_can_cancel_an_overdue_errand(
    client: TestClient, outsider: Any, settle: Settle, points: Points, rt: Runtime
) -> None:
    """行家的评审：成交后对方不送，文档说可以撤单，但协议里没有对应的消息，外部发起方的积分被卡死。
    现在过了约定时间 15 分钟，对成交的那个任务发 errand.close 就是超时撤单。"""
    helper = Phone.claim(client, "s01")
    reply = _send(client, outsider, "s01", outsider.offer("Xlate001", CARD))
    task_id = reply.json()["task"]["id"]
    helper.approve("accept_offer")
    settle()
    task = client.get(f"/a2a/s01/tasks/{task_id}", headers=outsider.auth).json()
    terms = external.payload(task)["terms"]
    confirm = {
        "type": "errand.confirm", "termsVersion": terms["version"], "termsHash": terms["hash"],
        "consent": outsider.owner.consent(
            outsider.id, "Xlate001", "confirm", ["spend", "meet"], 4, terms["hash"]
        ),
    }  # fmt: skip
    assert _send(client, outsider, "s01", confirm, task_id=task_id, wait=False).status_code == 200
    early = _send(client, outsider, "s01", {"type": "errand.close"}, task_id=task_id)
    assert early.status_code == 409
    assert "15 分钟" in early.json()["error"]["message"]
    rt.skew += timedelta(minutes=50 + 16)
    late = _send(client, outsider, "s01", {"type": "errand.close"}, task_id=task_id)
    assert late.status_code == 200, late.text
    assert late.json()["task"]["status"]["state"] == "TASK_STATE_FAILED"
    assert points(outsider.id) == 100
    assert rt.read(lambda e: e.reputation("s01"))[1] == 0  # 外部豚豚没办成过两单，它记的这一笔还不算口碑


def test_the_sample_script_reuses_one_mandate_and_closes_what_it_opened(
    client: TestClient, settle: Settle, rt: Runtime, points: Points
) -> None:
    """评委的评审：README 让导师跑的外部脚本，第一位一回绝就以 403 失败，还留下一张挂单。
    半夜（谁都不接）跑一遍：脚本拿同一份授权书问满 12 位，给出说得通的结局，并在退出前自己把单关掉。"""
    rt.set_clock("02:00")
    said: list[str] = []
    with pytest.raises(external.Stuck) as stuck:
        external.run(client, said.append, poll=0, limit=20, tick=lambda: settle(5))
    assert "问了 12 位" in str(stuck.value)
    assert "已关单，积分已退回" in str(stuck.value)
    assert sum(line.startswith("问 ") for line in said) == 12
    board = client.get("/api/board").json()
    assert (board["stats"]["open"], board["stats"]["ledger_balanced"]) == (0, True)
    newcomer = rt.read(
        lambda e: [s.points for s in e.session.query(type(e.student("s01"))).filter_by(external=True)]
    )
    assert newcomer == [100]
