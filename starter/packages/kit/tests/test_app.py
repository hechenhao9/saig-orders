"""应用工厂的行为：调用记录不和业务抢锁、先入库再回包、补列、流式出错的形状、限流。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from saigkit import LLMDep, Order, SessionDep, Settings, create_app
from saigkit.app import sse_response
from saigkit.db import TYPE_ANNOTATIONS, make_engine, sync_schema
from saigkit.llm import FakeLLM, LLMUnavailable, Provenance, TextStream, user
from saigkit.llm.calls import CallLog
from saigkit.llm.types import CallRecord, LLMRateLimited


class Base(DeclarativeBase):
    type_annotation_map = TYPE_ANNOTATIONS


class Memo(Base):
    __tablename__ = "test_memos"

    id: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[str]


router = APIRouter()


@router.post("/api/memos")
def create_memo(session: SessionDep, llm: LLMDep) -> dict[str, int]:
    memo = Memo(body="草稿")
    session.add(memo)
    session.flush()  # 先存一行、再带着 id 调模型：最自然的写法，此时手里拿着写锁
    memo.body = llm.chat([user(f"润色第 {memo.id} 条")], purpose="润色").text
    return {"id": memo.id}


@router.get("/api/memos/{memo_id}")
def read_memo(memo_id: int, session: SessionDep) -> dict[str, str]:
    return {"body": session.get_one(Memo, memo_id).body}


def _stream(pieces: list[str], fail: Exception | None = None) -> TextStream:
    def gen():  # type: ignore[no-untyped-def]
        yield from pieces
        if fail:
            raise fail

    return TextStream(gen(), lambda: Provenance(source="model", model="m"))


@router.get("/api/stream/{kind}")
def stream(kind: str):  # type: ignore[no-untyped-def]
    fail = {"ok": None, "llm": LLMUnavailable("大模型暂时不可用"), "bug": ZeroDivisionError()}[kind]
    return sse_response(_stream(["你", "好"], fail))


@pytest.fixture
def order(tmp_path: Path) -> Order:
    return Order(slug="99-test", number="99", title="测试", port=8199, root=tmp_path)


def _settings(tmp_path: Path, **over: object) -> Settings:
    return Settings(_env_file=None, data_dir=tmp_path, **over)  # type: ignore[arg-type]


def test_recording_a_call_does_not_wait_on_the_business_write_lock(order: Order, tmp_path: Path) -> None:
    """用真实的数据库文件，模型客户端是真的（对着假 HTTP）：记录和业务各写各的文件。"""
    import httpx

    def upstream(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "润色好了"}}]})

    settings = _settings(tmp_path, llm_base_url="https://llm.test/v1", llm_model_fast="m")
    app = create_app(order, routers=[router], metadata=Base.metadata, settings=settings)
    app.state.llm._http = httpx.Client(
        base_url="https://llm.test/v1/", transport=httpx.MockTransport(upstream)
    )

    with TestClient(app) as http:
        created = http.post("/api/memos")
        assert created.status_code == 200, created.text
        assert http.get(f"/api/memos/{created.json()['id']}").json() == {"body": "润色好了"}
        assert http.get("/api/ai/status").json()["calls"] == 1
    assert (tmp_path / "99-test.calls.db").is_file()


def test_the_row_is_committed_before_the_response_body_is_sent(order: Order, tmp_path: Path) -> None:
    llm = FakeLLM()
    llm.script("润色", "好")
    app = create_app(order, routers=[router], metadata=Base.metadata, settings=_settings(tmp_path), llm=llm)
    seen: list[int] = []

    async def spy(scope, receive, send):  # type: ignore[no-untyped-def]
        async def checked_send(message):  # type: ignore[no-untyped-def]
            if message["type"] == "http.response.body" and scope["path"] == "/api/memos":
                with app.state.session_factory() as other:  # 另一个连接此刻能不能看到这一行
                    seen.append(len(other.scalars(select(Memo)).all()))
            await send(message)

        await app(scope, receive, checked_send)

    with TestClient(spy) as http:
        http.post("/api/memos")
    assert seen == [1]


def test_stream_events_end_with_provenance_and_done(order: Order, tmp_path: Path) -> None:
    app = create_app(
        order, routers=[router], metadata=Base.metadata, settings=_settings(tmp_path), llm=FakeLLM()
    )
    with TestClient(app) as http:
        lines = [ln for ln in http.get("/api/stream/ok").text.splitlines() if ln]
    assert json.loads(lines[-2][5:])["provenance"]["model"] == "m"
    assert lines[-1] == "data: [DONE]"


@pytest.mark.parametrize(("kind", "code"), [("llm", "llm_unavailable"), ("bug", "server_error")])
def test_a_stream_that_fails_midway_says_so(order: Order, tmp_path: Path, kind: str, code: str) -> None:
    app = create_app(
        order, routers=[router], metadata=Base.metadata, settings=_settings(tmp_path), llm=FakeLLM()
    )
    with TestClient(app) as http:
        lines = [ln for ln in http.get(f"/api/stream/{kind}").text.splitlines() if ln]
    assert json.loads(lines[-2][5:])["error"]["code"] == code
    assert lines[-1] == "data: [DONE]"


def test_call_log_refuses_once_the_hourly_cap_is_reached() -> None:
    log = CallLog("sqlite://", max_per_hour=2)
    call = CallRecord(purpose="p", role="fast", model="m", ms=1, ok=True)
    log.guard()
    log.record(call)
    log.record(call)
    with pytest.raises(LLMRateLimited):
        log.guard()


def test_sync_schema_adds_new_columns_to_an_existing_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with engine.begin() as conn:  # 上一版留下的表：没有 body 列
        conn.execute(text("CREATE TABLE test_memos (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO test_memos (id) VALUES (1)"))

    with pytest.raises(RuntimeError, match="缺少必填列 body"):
        sync_schema(engine, Memo.metadata)  # 必填又没默认值：明确报错，不带病启动

    Memo.__table__.c.body.nullable = True
    try:
        sync_schema(engine, Memo.metadata)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id, body FROM test_memos")).all() == [(1, None)]
    finally:
        Memo.__table__.c.body.nullable = False
