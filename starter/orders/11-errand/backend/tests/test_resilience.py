"""不靠“当场做完”的旁路也站得住：真实节奏、另开进程的客户端、进程重启、跨午夜。

第一轮评审时所有测试都跑在一个把等待全部跳过的开关上，所以真实节奏下才出现的问题一条都没测到
（第三方脚本按文档走不通、重启后计时全丢、23:50 下的单立刻超时）。这个文件专门盯这些。
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from order11.models import Job
from order11.runtime import Runtime
from order11.testing import LUNCH, Phone, ScriptedLLM, load_tool
from sqlalchemy import func, select

from saigkit import Settings

TOOLS = Path(__file__).resolve().parents[2] / "tools"
verifier = load_tool("verify_receipt")
Settle = Callable[..., None]


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[str]:
    """一个真的在听端口的服务：后台循环开着，按真实节奏走（只是把节奏调快到零点几秒一步）。"""
    from order11.wiring import build

    monkeypatch.delenv("ERRAND_MANUAL_JOBS", raising=False)
    monkeypatch.setenv("ERRAND_PACE", "0.15")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app = build(settings=Settings(_env_file=None, data_dir=tmp_path), llm=ScriptedLLM())
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{base}/api/health", trust_env=False).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    app.state.runtime.set_clock("11:40")
    yield base
    server.should_exit = True
    thread.join(timeout=5)


def test_third_party_script_in_another_process_at_real_pace(live: str, tmp_path: Path) -> None:
    """照 README 的写法，另开一个进程跑第三方脚本：它只认协议，按真实节奏等对方回话，走完一整单。"""
    done = subprocess.run(
        [sys.executable, str(TOOLS / "external_agent.py"), live],
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    printed = done.stdout[done.stdout.index("{\n") :]
    result = json.loads(printed)
    (tmp_path / "receipt.json").write_text(json.dumps(result["receipt"]), encoding="utf-8")
    (tmp_path / "jwks.json").write_text(json.dumps(result["jwks"]), encoding="utf-8")
    checked = subprocess.run(
        [sys.executable, str(TOOLS / "verify_receipt.py"), str(tmp_path / "receipt.json"),
         str(tmp_path / "jwks.json")],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert checked.returncode == 0, checked.stdout
    assert "不通过" not in checked.stdout
    stats = httpx.get(f"{live}/api/board", trust_env=False).json()["stats"]
    assert stats["completed"] == 1
    assert stats["ledger_balanced"] is True


def test_blocking_send_waits_for_the_owner_not_for_the_first_reply(live: str) -> None:
    """第一轮评审的硬伤：阻塞发送在“我去问主人”这句就返回了。现在它等到真的轮到来访者（或者任务结束）。"""
    external = load_tool("external_agent")
    with httpx.Client(base_url=live, timeout=60, trust_env=False) as http:
        me = external.Session(http)
        card = {
            "item": "豆浆",
            "pickup": "一食堂",
            "dropoff": "西1舍",
            "deadline": "23:50",
            "fee": 4,
            "goods": 0,
            "note": "",
        }
        started = time.monotonic()
        task = me.send(f"{live}/a2a/s01", external.message("你好", me.offer("Xblocking1", card)))
        waited = time.monotonic() - started
        assert task["status"]["state"] in ("TASK_STATE_AUTH_REQUIRED", "TASK_STATE_REJECTED")
        assert external.payload(task).get("type") in ("errand.accept", "errand.decline")
        assert waited >= 0.15  # 确实等了模拟主人“想一想”的时间，不是立刻返回
        # 说了不等：立刻返回，状态是“对方在忙”
        quick = me.send(f"{live}/a2a/s04", external.message("你好", me.offer("Xblocking2", card), wait=False))
        assert quick["status"]["state"] in ("TASK_STATE_WORKING", "TASK_STATE_REJECTED")


def test_stream_delivers_each_state_change_as_it_happens(live: str) -> None:
    external = load_tool("external_agent")
    with httpx.Client(base_url=live, timeout=60, trust_env=False) as http:
        me = external.Session(http)
        card = {
            "item": "豆浆",
            "pickup": "一食堂",
            "dropoff": "西1舍",
            "deadline": "23:50",
            "fee": 4,
            "goods": 0,
            "note": "",
        }
        body = external.message("你好", me.offer("Xstream01", card))
        states: list[str] = []
        with http.stream("POST", "/a2a/s01/message:stream", json=body, headers=me.auth) as reply:
            assert reply.headers["content-type"].startswith("text/event-stream")
            for line in reply.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                status = (event.get("task") or event.get("statusUpdate") or {}).get("status")
                if status:
                    states.append(status["state"])
                if states and states[-1] in ("TASK_STATE_AUTH_REQUIRED", "TASK_STATE_REJECTED"):
                    break
    assert states[0] == "TASK_STATE_WORKING"
    assert states[-1] in ("TASK_STATE_AUTH_REQUIRED", "TASK_STATE_REJECTED")


def _app(tmp_path: Path, llm: ScriptedLLM) -> Any:
    from order11.wiring import build

    return build(settings=Settings(_env_file=None, data_dir=tmp_path), llm=llm)


def test_scheduled_work_survives_a_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """进程在“等模拟主人回话”的时候被杀掉：重启后排好的事还在，这一单接着走完；平台的钥匙也还是那一把。"""
    monkeypatch.setenv("ERRAND_MANUAL_JOBS", "1")
    monkeypatch.setenv("ERRAND_PACE", "1")
    llm = ScriptedLLM(cards=[dict(LUNCH)])
    with TestClient(_app(tmp_path, llm)) as first:
        rt: Runtime = first.app.state.runtime  # type: ignore[attr-defined]
        rt.set_clock("11:40")
        me = Phone.claim(first, "s05", with_key=True)
        errand = me.post(
            "/api/me/errands", {"text": "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"}
        )
        me.approve("confirm_card")
        waiting = rt.read(lambda e: e.session.scalar(select(func.count()).select_from(Job))) or 0
        assert waiting > 0  # 模拟主人还在“想”
        assert me.errand(errand["id"])["status"] == "dispatching"
        kid = first.get("/.well-known/jwks.json").json()["keys"][0]["kid"]
        card = first.get("/a2a/s01/.well-known/agent-card.json").json()

    with TestClient(_app(tmp_path, llm)) as second:  # 同一个数据目录，新的进程
        rt = second.app.state.runtime  # type: ignore[attr-defined]
        rt.set_clock("11:40")
        me = Phone(second, "s05", me.session, me.key)  # 凭据和钥匙都在“手机”上，服务器重启不影响
        assert second.get("/.well-known/jwks.json").json()["keys"][0]["kid"] == kid
        external = load_tool("external_agent")
        assert external.card_signed_by_platform(card, second.get("/.well-known/jwks.json").json())
        rt.run_until_idle()
        assert me.errand(errand["id"])["status"] == "negotiating"
        me.approve("confirm_terms")
        rt.run_until_idle()
        assert me.errand(errand["id"])["status"] == "delivered"


def test_a_job_taken_but_not_finished_is_redone_after_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERRAND_MANUAL_JOBS", "1")
    llm = ScriptedLLM(cards=[dict(LUNCH)])
    with TestClient(_app(tmp_path, llm)) as first:
        rt: Runtime = first.app.state.runtime  # type: ignore[attr-defined]
        rt.set_clock("11:40")
        me = Phone.claim(first, "s05")
        me.post("/api/me/errands", {"text": "帮我从二食堂带份黄焖鸡米饭到宿舍，十二点半前，跑腿费 3 分"})
        me.approve("confirm_card")
        rt.skew += timedelta(seconds=30)
        taken = rt._take()  # 取走了，标了“已开始”，然后进程没了
        assert taken
    with TestClient(_app(tmp_path, llm)) as second:
        rt = second.app.state.runtime  # type: ignore[attr-defined]
        started = rt.read(
            lambda e: e.session.scalar(
                select(func.count()).select_from(Job).where(Job.started_at.is_not(None))
            )
        )
        assert started == 0  # 启动时放回去了，会重做


def test_an_errand_placed_just_before_midnight_is_due_tomorrow(
    me: Phone, llm: ScriptedLLM, settle: Settle, rt: Runtime
) -> None:
    """23:50 下单、00:20 前送到：截止时间是明天凌晨，不是“今天的 00:20 早就过了”。"""
    rt.set_clock("23:50")
    llm.cards.append({**LUNCH, "pickup": "校内超市", "item": "可乐", "deadline": "00:20"})
    errand = me.post("/api/me/errands", {"text": "帮我从校内超市带瓶可乐到宿舍，00:20 前，跑腿费 3 分"})
    assert errand["card"]["deadline"] == "00:20"
    me.approve("confirm_card")
    errand = me.errand(errand["id"])
    due, created = errand["due_at"], errand["created_at"]
    assert due[:10] > created[:10] or due[11:16] > created[11:16]  # 截止在下单之后
    settle(20)
    assert me.errand(errand["id"])["closed_reason"] != "到了最晚时间还没成交，冻结的积分已退回"
    # 成交以后马上想以“对方超时”为由撤单：不行，还没到点
    if me.errand(errand["id"])["status"] == "negotiating":
        me.approve("confirm_terms")
        refused = me.http.post(f"/api/errands/{errand['id']}/cancel", headers=me.auth)
        assert refused.status_code == 409


@pytest.mark.parametrize("zone", ["UTC", "America/New_York", "Asia/Shanghai"])
def test_deadline_means_campus_time_wherever_the_server_is(
    me: Phone, llm: ScriptedLLM, rt: Runtime, monkeypatch: pytest.MonkeyPatch, zone: str
) -> None:
    """库里的最晚时间不带时区。服务器放在哪个时区，读出来都得是校园时间的那个钟点，不能差出几个小时。"""
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        llm.cards.append(dict(LUNCH))
        errand = me.post("/api/me/errands", {"text": "帮我从二食堂带份黄焖鸡到宿舍，十二点半前"})
        me.approve("confirm_card")
        due = rt.read(lambda e: e.due(e.errand(errand["id"])))  # 新开的会话：从库里读回来的
        assert (due.hour, due.minute, due.utcoffset()) == (12, 30, timedelta(hours=8))
        left = rt.read(lambda e: (e.due(e.errand(errand["id"])) - e.now()).total_seconds() // 60)
        assert 45 <= left <= 50  # 现在是校园时间 11:40，离 12:30 还有 50 分钟
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_a_second_process_on_the_same_data_directory_refuses_to_start(tmp_path: Path) -> None:
    """串行执行、通知和限速都在进程内存里：同一份数据起两份会各算各的，所以第二份当场报错。"""
    second = TestClient(_app(tmp_path, ScriptedLLM()))
    with TestClient(_app(tmp_path, ScriptedLLM())), pytest.raises(RuntimeError, match="只支持单进程"):
        second.__enter__()
    with TestClient(_app(tmp_path, ScriptedLLM())) as again:  # 前一份退出后可以正常再起
        assert again.get("/api/world").status_code == 200
