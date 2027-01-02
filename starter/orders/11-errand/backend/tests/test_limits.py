"""边界上的事：消息多大、出错的后台事务怎么办、名片签给哪个地址、外部豚豚能叫什么、什么时候不自动放款。

都是第二轮评审里工程师和行家指出来的。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from order11 import mandate
from order11.models import Job
from order11.runtime import MAX_ATTEMPTS, Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM, load_tool
from sqlalchemy import select

external = load_tool("external_agent")
helper_tool = load_tool("external_helper")
Settle = Callable[..., None]
SAID = "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"
NIGHT = "帮我从二食堂带一份黄焖鸡米饭到东3舍，4点前，跑腿费 3 分，饭钱先垫最多 15 分"
THEIRS = "http://127.0.0.1:9100"


def test_oversized_bodies_are_refused_before_they_are_read(client: TestClient) -> None:
    """工程师的评审：A2A 消息不限大小，一个 50 MB 的请求会被整个读进内存。现在 64 KB 封顶，分块上传不收。"""
    who = external.Session(client)
    big = external.message("你好" + "啊" * 40_000, {"type": "errand.close"})
    reply = client.post("/a2a/s01/message:send", json=big, headers=who.auth)
    assert reply.status_code == 413
    assert reply.json()["error"]["status"] == "INVALID_ARGUMENT"
    assert client.post("/a2a/s01/rpc", content=b"x" * 70_000, headers=who.auth).status_code == 413
    page = client.post("/api/external/register", content=b"{" + b" " * 70_000 + b"}")
    assert (page.status_code, page.json()["code"]) == (413, "body_not_accepted")
    chunks = (part for part in (b'{"name":', b'"x"}'))
    assert client.post("/api/external/register", content=chunks).status_code == 411
    ok = client.post(
        "/a2a/s01/message:send", json=external.message("你好", {"type": "errand.close"}), headers=who.auth
    )
    assert ok.status_code != 413


def test_a_timestamp_without_a_timezone_is_a_client_error(client: TestClient) -> None:
    """工程师的评审：statusTimestampAfter 不带时区，服务端 500。现在是 400，并说清楚要什么。"""
    who = external.Session(client)
    bare = client.get("/a2a/s01/tasks?statusTimestampAfter=2027-01-02T04:00:00", headers=who.auth)
    assert bare.status_code == 400
    assert "时区" in bare.json()["error"]["message"]
    assert (
        client.get("/a2a/s01/tasks?statusTimestampAfter=2027-01-02T04:00:00Z", headers=who.auth).status_code
        == 200
    )


def test_a_failing_job_is_retried_then_parked_where_the_operator_can_see_it(
    client: TestClient,
    me: Phone,
    llm: ScriptedLLM,
    settle: Settle,
    rt: Runtime,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """工程师的评审：后台的事（自动放款、到点收场）出一次错就被删掉，冻结的积分再没人管。
    现在失败的事留在表里，隔一会儿重试；好了就照常做完；一直不好，标出来给运营看。"""
    llm.cards.append(dict(LUNCH))
    errand = me.post("/api/me/errands", {"text": SAID})
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    assert me.errand(errand["id"])["status"] == "delivered"

    real = rt._job_auto_release
    calls: list[str] = []

    def broken(**args: Any) -> None:
        calls.append(args["errand"])
        raise RuntimeError("数据库暂时写不进去")

    monkeypatch.setattr(rt, "_job_auto_release", broken)
    settle(1900)
    job = rt.read(lambda e: e.session.scalars(select(Job).where(Job.kind == "auto_release")).one())
    assert 1 <= len(calls) < MAX_ATTEMPTS  # 隔得越来越久地重试，没有一出错就丢掉
    assert (job.attempts, job.error, job.dead) == (len(calls), "RuntimeError", False)
    assert me.errand(errand["id"])["frozen"] == 3  # 积分还冻着，没有丢

    monkeypatch.setattr(rt, "_job_auto_release", real)  # 故障好了：下一次重试就做成
    settle(400)
    assert me.errand(errand["id"])["status"] == "completed"
    assert rt.read(lambda e: e.session.scalars(select(Job).where(Job.kind == "auto_release")).all()) == []


def test_a_job_that_never_succeeds_is_marked_for_the_operator(
    client: TestClient, rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERRAND_OPERATOR_TOKEN", "ops-secret")
    monkeypatch.setattr(rt, "_job_expire", lambda **_: 1 / 0)
    rt.run(lambda e: e.schedule("expire", 1, ask=999))
    for _ in range(MAX_ATTEMPTS + 2):
        rt.run_until_idle(400)
    stuck = client.get("/api/ops/jobs", headers={"Authorization": "Bearer ops-secret"}).json()
    assert [(job["kind"], job["attempts"], job["error"]) for job in stuck] == [
        ("expire", MAX_ATTEMPTS, "ZeroDivisionError")
    ]
    assert client.get("/api/ops/jobs").status_code == 401


def test_the_card_is_signed_for_the_configured_address_not_for_the_host_header(
    client: TestClient, rt: Runtime
) -> None:
    """行家的评审：名片上的接口地址取自请求的 Host 头，再由平台签名。攻击者带上自己的域名来取，
    就得到一张“平台签名的、接口指向攻击者”的名片。现在地址只来自配置；没配置时只认本机和内网。"""
    evil = client.get("/a2a/s01/.well-known/agent-card.json", headers={"Host": "evil.example"})
    assert evil.status_code == 400
    assert "ERRAND_PUBLIC_URL" in evil.json()["error"]["message"]
    assert client.get("/a2a/agents", headers={"Host": "evil.example"}).status_code == 400
    rt.public_url = "https://tuntun.example"
    card = client.get("/a2a/s01/.well-known/agent-card.json", headers={"Host": "evil.example"}).json()
    assert {i["url"].split("/a2a/")[0] for i in card["supportedInterfaces"]} == {"https://tuntun.example"}
    assert "evil" not in json.dumps(card)


def test_the_card_signature_covers_exactly_what_the_official_sdk_canonicalises(client: TestClient) -> None:
    """名片签名的算法和官方 SDK 一致：去掉空值、按 RFC 8785 排好再签；带有效期。
    这里按同一算法自己验一遍；拿官方 SDK 本身来验的是 tools/check_card_sdk.py（要另装 SDK）。"""
    card = client.get("/a2a/s01/.well-known/agent-card.json").json()
    jwks = client.get("/.well-known/jwks.json").json()
    [signature] = card["signatures"]
    protected = json.loads(mandate.b64u_decode(signature["protected"]))
    assert protected["exp"] - protected["iat"] == 24 * 3600  # 有效期签在签名头里
    assert "null" not in json.dumps(card)
    unsigned = {k: v for k, v in card.items() if k != "signatures"}
    key = next(k for k in jwks["keys"] if k["kid"] == protected["kid"])
    body = mandate.b64u(mandate.canonical(mandate.without_empty(unsigned)).encode())
    signing_input = f"{signature['protected']}.{body}"
    assert mandate.verify(key, signing_input, signature["signature"])


@pytest.mark.parametrize("name", ["系统通知", "豚豚校园客服", "平台", "林小满", "管理员小王"])
def test_an_external_agent_cannot_pose_as_the_system_or_as_a_student(client: TestClient, name: str) -> None:
    """行家的评审：外部豚豚可以叫“系统通知”，它说的话会出现在本站主人的屏幕上。"""
    reply = client.post("/api/external/register", json={"name": name, "dorm": "西2舍"})
    assert reply.status_code == 422, name
    assert (
        client.post("/api/external/register", json={"name": "隔壁学校的阿布", "dorm": "西2舍"}).status_code
        == 200
    )


@pytest.fixture
def helper(client: TestClient, rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setenv("ERRAND_ALLOW_LOCAL_ENDPOINTS", "1")
    owner = external.Owner()
    registered = helper_tool.register(client, owner, THEIRS, dorm="东3舍")
    app = helper_tool.build(owner, registered, client, min_fee=4)
    rt.http = TestClient(app, base_url=THEIRS)  # type: ignore[assignment]
    rt.set_clock("03:00")
    return {"me": registered, "app": app}


def test_a_first_time_external_helper_is_not_paid_on_silence(
    client: TestClient, me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle,
    points: Callable[[str], int], monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """行家的评审：外部豚豚自己报“送到了、垫了 15 分”，主人睡着了，30 分钟后积分就自动给了它。
    现在第一次来的外部豚豚不自动放款：到点转人工，积分继续冻结；主人醒来仍然可以自己确认。"""
    llm.cards.append({**LUNCH, "deadline": "04:00", "goods": 15})
    errand = me.post("/api/me/errands", {"text": NIGHT})
    me.approve("confirm_card")
    settle()
    me.approve("confirm_terms")
    settle()
    assert me.errand(errand["id"])["status"] == "delivered"
    settle(1900)
    after = me.errand(errand["id"])
    assert (after["status"], after["frozen"]) == ("disputed", 19)
    assert "第一次来的外部豚豚" in after["dispute_note"]
    assert points(helper["me"]["agent"]) == 100
    monkeypatch.setenv("ERRAND_OPERATOR_TOKEN", "ops-secret")
    waiting = client.get("/api/ops/disputes", headers={"Authorization": "Bearer ops-secret"}).json()
    assert [row["errand"] for row in waiting] == [errand["id"]]


def test_terms_with_a_different_auto_release_window_are_not_believed(
    me: Phone, llm: ScriptedLLM, helper: dict[str, Any], settle: Settle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """行家的评审：外部接单方可以在约定里把“自动放款”改成别的时间。现在只认 30 分钟。"""
    honest = helper_tool._seal
    monkeypatch.setattr(helper_tool, "_seal", lambda terms: honest({**terms, "autoReleaseMinutes": 45}))
    llm.cards.append({**LUNCH, "deadline": "04:00", "goods": 15})
    errand = me.post("/api/me/errands", {"text": NIGHT})
    me.approve("confirm_card")
    settle()
    assert [a for a in me.get("/api/me/asks") if a["kind"] == "confirm_terms"] == []
    assert "只认 30 分钟" in str(me.errand(errand["id"])["tasks"][0]["reasons"])


def test_the_demo_clock_can_be_switched_off(
    client: TestClient, me: Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    """演示时钟是给评委试不同钟点用的；正式用的时候用 ERRAND_DEMO_CLOCK=0 关掉，谁也拨不了。"""
    assert me.http.post("/api/clock", json={"time": "12:00"}, headers=me.auth).status_code == 200
    monkeypatch.setenv("ERRAND_DEMO_CLOCK", "0")
    assert me.http.post("/api/clock", json={"time": "13:00"}, headers=me.auth).status_code == 404
    assert client.get("/api/world").json()["clock"].startswith("12:0")
