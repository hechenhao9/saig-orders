"""反方向：本站的豚豚去请“别人家的豚豚”帮忙。对方是 tools/external_helper.py，一只只照协议文档写的第三方。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11 import outbound
from order11.runtime import Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM, load_tool

helper_tool = load_tool("external_helper")
external = load_tool("external_agent")
verify = load_tool("verify_receipt")

THEIRS = "http://127.0.0.1:9100"
SENTENCE = "帮我从二食堂带一份黄焖鸡米饭到东3舍，4点前，跑腿费 3 分，饭钱先垫最多 15 分"
Settle = Callable[..., None]


@pytest.fixture
def helper(client: TestClient, rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """一只登记了地址的第三方接单豚豚。凌晨三点，本站的同学都在睡觉，只有它有空。"""
    monkeypatch.setenv("ERRAND_ALLOW_LOCAL_ENDPOINTS", "1")
    owner = external.Owner()
    registered = helper_tool.register(client, owner, THEIRS, dorm="东3舍")
    app = helper_tool.build(owner, registered, client, min_fee=4)
    rt.http = TestClient(app, base_url=THEIRS)  # type: ignore[assignment]
    rt.set_clock("03:00")
    return {"me": registered, "app": app}


def _start(me: Phone, llm: ScriptedLLM, settle: Settle) -> dict[str, Any]:
    llm.cards.append({**LUNCH, "deadline": "04:00", "goods": 15})
    errand = me.post("/api/me/errands", {"text": SENTENCE})
    me.approve("confirm_card")
    settle()
    return dict(me.errand(errand["id"]))


def test_site_agent_hires_a_third_party_helper_end_to_end(
    client: TestClient, me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle,
    rt: Runtime, points: Callable[[str], int],
) -> None:  # fmt: skip
    errand = _start(me, llm, settle)

    # 对方的豚豚还价 4 分，带着它主人签名的授权书；本站验过才拿给沈星河看
    terms_ask = me.open_ask("confirm_terms")
    assert "4 分" in terms_ask["prompt"]
    me.approve("confirm_terms")
    settle()
    errand = me.errand(errand["id"])
    assert errand["helper_id"] == helper["me"]["agent"]
    assert errand["status"] == "delivered"  # 本站按自己的节奏去对方那里查了几次进度
    assert errand["spent"] == 15

    me.approve("confirm_delivery")
    settle()
    done = me.errand(errand["id"])
    assert done["status"] == "completed"
    theirs = next(iter(helper["app"].state.jobs.values()))
    assert theirs.state == "TASK_STATE_COMPLETED"  # 对方那边也收到了回执
    assert [points(who) for who in (me.student, helper["me"]["agent"])] == [100 - 19, 100 + 19]

    # 它说的话原样留档，没有一句是本站替它编的，也没有交给本站的大模型润色
    said = [m for m in done["messages"] if m["sender_id"] == helper["me"]["agent"]]
    assert [m["kind"] for m in said][:1] == ["errand.accept"]
    assert [m["kind"] for m in said].count("errand.progress") == 3
    assert all(m["provenance"]["source"] == "rule" for m in said)

    # 回执验得过：发单和两次确认是沈星河手机签的，接单那一份是对方主人自己的钥匙签的
    task = rt.read(lambda e: e.task_view(e.task(errand["task_id"])))
    receipt = next(p.data for p in task.artifacts[0].parts if p.data is not None)
    checks = verify.verify(receipt, client.get("/.well-known/jwks.json").json())
    assert all(ok for ok, _ in checks), [text for ok, text in checks if not ok]
    assert [m["custody"] for m in receipt["mandates"]] == ["device", "external", "device", "device"]


def test_helper_is_called_with_its_own_callback_token_not_the_site_token(
    client: TestClient, me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle, rt: Runtime
) -> None:
    """本站去找外部豚豚时出示的是它登记时自己定的凭据；本站发给它的令牌不会被送出门。"""
    seen: list[str] = []
    inner = rt.http

    class Spy:
        def stream(self, method: str, url: str, **kw: Any) -> Any:
            seen.append(kw["headers"]["Authorization"])
            return inner.stream(method, url, **kw)

        def close(self) -> None:
            inner.close()

    rt.http = Spy()  # type: ignore[assignment]
    _start(me, llm, settle)
    assert seen
    assert set(seen) == {f"Bearer {helper['me']['callback']}"}
    assert helper["me"]["token"] not in str(seen)


def test_terms_that_do_not_match_the_card_are_not_believed(
    me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """对方把东西换了再算一个“正确”的指纹：本站不采信，也不会拿去问主人。"""
    honest = helper_tool._seal
    monkeypatch.setattr(helper_tool, "_seal", lambda terms: honest({**terms, "item": "两份黄焖鸡米饭"}))
    errand = _start(me, llm, settle)
    assert [a for a in me.get("/api/me/asks") if a["kind"] == "confirm_terms"] == []
    task = errand["tasks"][0]
    assert task["state"] == "TASK_STATE_REJECTED"
    assert "不被采信" in str(task["reasons"])


def test_helper_cannot_claim_more_than_the_agreed_cap(
    me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle
) -> None:
    """对方送到时报的代垫超过约定的上限：这条进度不认，单子不会进入“等确认收货”。"""
    errand = _start(me, llm, settle)
    for job in helper["app"].state.jobs.values():
        job.terms["goods"] = 40  # 对方私下把上限改大，送到时就会多报
    me.approve("confirm_terms")
    settle()
    errand = me.errand(errand["id"])
    assert errand["status"] == "in_progress"
    assert errand["spent"] == 0


def test_unreachable_helper_counts_as_a_decline(
    me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle, rt: Runtime
) -> None:
    class Down:
        def stream(self, *_: object, **__: object) -> None:
            raise outbound.httpx.ConnectError("refused")

        def close(self) -> None:
            pass

    rt.http = Down()  # type: ignore[assignment]
    errand = _start(me, llm, settle)
    assert errand["tasks"][0]["state"] == "TASK_STATE_REJECTED"
    assert "联系不上" in str(errand["tasks"][0]["reasons"])
    assert errand["frozen"] in (0, 18)  # 没人能接：要么已经退回，要么还在问下一轮，都不会丢


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com", "http://user:pw@example.com", "http://127.0.0.1:9", "http://10.0.0.8/a2a", "http://[::1]/",
     "http://169.254.169.254/latest/meta-data", "http://0.0.0.0:80"],
)  # fmt: skip
def test_endpoints_that_point_inward_are_refused(client: TestClient, url: str) -> None:
    body = {"name": "探子", "dorm": "西2舍", "endpoint": url}
    reply = client.post("/api/external/register", json=body)
    assert reply.status_code == 422
    with pytest.raises(outbound.Unreachable):
        outbound.check_endpoint(url)


def test_helper_without_endpoint_is_never_asked(
    client: TestClient, me: Phone, llm: ScriptedLLM, settle: Settle, rt: Runtime
) -> None:
    client.post("/api/external/register", json={"name": "只来请人的", "dorm": "东3舍"})
    rt.set_clock("03:00")
    errand = _start(me, llm, settle)
    asked = {t["agent_id"] for t in errand["tasks"]}
    externals = {s["id"] for s in client.get("/api/world").json()["students"] if s["external"]}
    assert externals
    assert not asked & externals


def test_oversized_and_slow_replies_are_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """对方回一个巨大的、或者一点一点挤出来的回复：边收边数，超了就断，不会先全读进内存再嫌大。"""
    monkeypatch.setenv("ERRAND_ALLOW_LOCAL_ENDPOINTS", "1")
    pulled = []

    def endless() -> Any:
        while True:
            pulled.append(1)
            yield b"x" * 64_000

    def big(_: outbound.httpx.Request) -> outbound.httpx.Response:
        return outbound.httpx.Response(200, content=endless())

    http = outbound.httpx.Client(transport=outbound.httpx.MockTransport(big))
    with pytest.raises(outbound.Unreachable, match="太大"):
        outbound.look(http, THEIRS, "t", "task-1")
    assert len(pulled) <= 6  # 256 KB 的上限：收到第五块就停了

    monkeypatch.setattr(outbound, "DEADLINE_SECONDS", -1.0)
    small = outbound.httpx.Client(
        transport=outbound.httpx.MockTransport(lambda _: outbound.httpx.Response(200, content=b"{}"))
    )
    with pytest.raises(outbound.Unreachable, match="太慢"):
        outbound.look(small, THEIRS, "t", "task-1")


def test_connection_goes_to_the_address_that_was_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """域名只解析一次：检查的是哪个 IP，连的就是哪个。第二次解析就算改指内网，也连不过去。"""
    answers = iter([[(2, 1, 6, "", ("93.184.216.34", 80))], [(2, 1, 6, "", ("10.0.0.5", 80))]])
    monkeypatch.setattr(outbound.socket, "getaddrinfo", lambda *_, **__: next(answers))
    seen: list[tuple[str, str]] = []

    def record(request: outbound.httpx.Request) -> outbound.httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        return outbound.httpx.Response(404)

    http = outbound.httpx.Client(transport=outbound.httpx.MockTransport(record))
    with pytest.raises(outbound.Unreachable):
        outbound.look(http, "http://helper.example", "t", "task-1")
    assert seen == [("93.184.216.34", "helper.example")]
