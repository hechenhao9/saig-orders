"""反方向：本站的豚豚去请“别人家的豚豚”帮忙。对方是 tools/external_helper.py，一只只照协议文档写的第三方。"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11 import outbound
from order11.testing import LUNCH, ScriptedLLM, load_tool

helper_tool = load_tool("external_helper")
external = load_tool("external_agent")
verify = load_tool("verify_receipt")

ME = "s05"
THEIRS = "http://127.0.0.1:9100"
SENTENCE = "帮我从二食堂带一份黄焖鸡米饭到东3舍，12:30前，跑腿费 3 分"


@pytest.fixture
def helper(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """一只登记了地址的第三方接单豚豚。凌晨三点，本站的同学都在睡觉，只有它有空。"""
    monkeypatch.setenv("ERRAND_ALLOW_LOCAL_ENDPOINTS", "1")
    owner = external.Owner()
    me = helper_tool.register(client, owner, THEIRS, dorm="东3舍")
    app = helper_tool.build(owner, me, min_fee=4)
    client.app.state.runtime.http = TestClient(app, base_url=THEIRS)  # type: ignore[attr-defined]
    assert client.post("/api/clock", json={"time": "03:00"}).status_code == 200
    return {"me": me, "app": app}


def _asks(client: TestClient, kind: str) -> list[dict[str, Any]]:
    return [a for a in client.get("/api/asks", params={"student_id": ME}).json() if a["kind"] == kind]


def _approve(client: TestClient, ask: dict[str, Any]) -> None:
    body = {"decision": "approve", "spend": True, "meet": True}
    assert client.post(f"/api/asks/{ask['id']}/answer", json=body).status_code == 200


def _start(client: TestClient, llm: ScriptedLLM) -> dict[str, Any]:
    llm.cards.append(LUNCH)
    errand = client.post(f"/api/students/{ME}/errands", json={"text": SENTENCE}).json()
    _approve(client, _asks(client, "confirm_card")[0])
    return client.get(f"/api/errands/{errand['id']}").json()


def test_site_agent_hires_a_third_party_helper_end_to_end(
    client: TestClient, llm: ScriptedLLM, helper: dict[str, Any]
) -> None:
    rt = client.app.state.runtime  # type: ignore[attr-defined]
    errand = _start(client, llm)

    # 对方的豚豚还价 4 分，带着它主人签名的授权书；本站验过才拿给沈星河看
    terms_ask = _asks(client, "confirm_terms")[0]
    assert "4 分" in terms_ask["prompt"]
    _approve(client, terms_ask)
    errand = client.get(f"/api/errands/{errand['id']}").json()
    assert (errand["status"], errand["helper_id"]) == ("in_progress", helper["me"]["agent"])

    for _ in range(3):  # 去对方那里查三次进度：取到了、在路上、送到了
        rt.check_remote(errand["task_id"])
    _approve(client, _asks(client, "confirm_delivery")[0])

    done = client.get(f"/api/errands/{errand['id']}").json()
    assert done["status"] == "completed"
    theirs = next(iter(helper["app"].state.jobs.values()))
    assert theirs.state == "TASK_STATE_COMPLETED"  # 对方那边也收到了回执
    points = [client.get(f"/api/students/{who}").json()["points"] for who in (ME, helper["me"]["agent"])]
    assert points == [96, 104]

    # 它说的话原样留档，没有一句是本站替它编的
    said = [m for m in done["messages"] if m["sender_id"] == helper["me"]["agent"]]
    assert [m["kind"] for m in said] == ["errand.accept", "text", *["errand.progress"] * 3]
    assert all(m["provenance"]["fallback_reason"] == "外部豚豚发来的原话" for m in said)

    # 回执里四份授权书都验得过，其中接单那一份是对方主人自己的钥匙签的
    task = rt.read(lambda e: e.task_view(e.task(errand["task_id"])))
    receipt = next(p.data for p in task.artifacts[0].parts if p.data is not None)
    checks = verify.verify(receipt)
    assert all(ok for ok, _ in checks), checks


def test_terms_that_do_not_match_the_card_are_not_believed(
    client: TestClient, llm: ScriptedLLM, helper: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """对方把东西换了再算一个“正确”的指纹：本站不采信，也不会拿去问主人。"""
    honest = helper_tool._seal
    monkeypatch.setattr(helper_tool, "_seal", lambda terms: honest({**terms, "item": "两份黄焖鸡米饭"}))
    errand = _start(client, llm)
    assert _asks(client, "confirm_terms") == []
    task = errand["tasks"][0]
    assert task["state"] == "TASK_STATE_REJECTED"
    assert "不被采信" in str(task["reasons"])


def test_unreachable_helper_counts_as_a_decline(
    client: TestClient, llm: ScriptedLLM, helper: dict[str, Any]
) -> None:
    rt = client.app.state.runtime  # type: ignore[attr-defined]

    class Down:
        def post(self, *_: object, **__: object) -> None:
            raise outbound.httpx.ConnectError("refused")

    rt.http = Down()
    errand = _start(client, llm)
    assert errand["tasks"][0]["state"] == "TASK_STATE_REJECTED"
    assert "联系不上" in str(errand["tasks"][0]["reasons"])
    assert errand["frozen"] in (0, 3)  # 没人能接：要么已经退回，要么还在问下一轮，都不会丢


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com",
        "http://user:pw@example.com",
        "http://127.0.0.1:9",
        "http://10.0.0.8/a2a",
        "http://[::1]/",
    ],
)
def test_endpoints_that_point_inward_are_refused(client: TestClient, url: str) -> None:
    body = {"name": "探子", "dorm": "西2舍", "endpoint": url}
    reply = client.post("/api/external/register", json=body)
    assert reply.status_code == 422
    with pytest.raises(outbound.Unreachable):
        outbound.check_endpoint(url)


def test_helper_without_endpoint_is_never_asked(client: TestClient, llm: ScriptedLLM) -> None:
    client.post("/api/external/register", json={"name": "只来请人的", "dorm": "东3舍"})
    assert client.post("/api/clock", json={"time": "03:00"}).status_code == 200
    errand = _start(client, llm)
    asked = {t["agent_id"] for t in errand["tasks"]}
    externals = {s["id"] for s in client.get("/api/world").json()["students"] if s["external"]}
    assert not asked & externals
