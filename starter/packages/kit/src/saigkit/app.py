"""应用工厂：每道题用 create_app() 得到一个配置好的 FastAPI 应用。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import MetaData
from starlette.exceptions import HTTPException as StarletteHTTPException

from saigkit.db import make_engine, make_session_factory, sqlite_url, sync_schema
from saigkit.events import EventBus
from saigkit.llm import LLM, LLMError, OpenAICompatLLM, Provenance, TextStream
from saigkit.llm.calls import CallLog
from saigkit.llm.calls import router as ai_router
from saigkit.order import Order
from saigkit.settings import Settings, get_settings

log = logging.getLogger("saigkit")

_MEMORY = "sqlite://"


def create_app(
    order: Order,
    *,
    routers: Sequence[APIRouter],
    metadata: MetaData,
    settings: Settings | None = None,
    llm: LLM | None = None,
    database_url: str | None = None,
    on_startup: Callable[[FastAPI], object] | None = None,
    on_shutdown: Callable[[FastAPI], object] | None = None,
) -> FastAPI:
    """组装一道题的后端。``metadata`` 是这道题自己的表（models.py 里 ``Base.metadata``）。

    ``settings``、``llm``、``database_url`` 平时不用传；测试里传入替身和内存数据库。
    ``on_startup`` 在建好表之后调用一次，用来写入初始数据、启动后台任务；``on_shutdown`` 在退出前调用，
    用来停掉它们。``app.state.data_dir`` 是这道题放文件的目录（用内存数据库时是 None）。
    """
    settings = settings or get_settings()
    url = database_url or settings.database_url
    data: Path | None = None
    if url:
        calls_url = _MEMORY if url == _MEMORY else url
    else:
        data = settings.resolved_data_dir()
        url, calls_url = sqlite_url(data / f"{order.slug}.db"), sqlite_url(data / f"{order.slug}.calls.db")
    engine = make_engine(url)
    call_log = CallLog(calls_url, max_per_hour=settings.llm_max_calls_per_hour)
    owned_llm = (
        OpenAICompatLLM(settings, recorder=call_log.record, guard=call_log.guard) if llm is None else None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        sync_schema(engine, metadata)
        if on_startup is not None:
            on_startup(app)
        log.info("#%s %s 已启动，数据库 %s", order.number, order.title, engine.url.render_as_string())
        yield
        if on_shutdown is not None:
            on_shutdown(app)
        if owned_llm is not None:
            owned_llm.close()
        call_log.close()
        engine.dispose()

    app = FastAPI(title=f"#{order.number} {order.title}", lifespan=lifespan, root_path=settings.root_path)
    app.state.settings = settings
    app.state.session_factory = make_session_factory(engine)
    app.state.call_log = call_log
    app.state.llm = llm or owned_llm
    app.state.order = order
    app.state.events = EventBus()
    app.state.data_dir = data

    _install_error_handlers(app)

    @app.get("/api/health", tags=["运行状态"], summary="健康检查，并告诉前端这是哪道题")
    def health() -> dict[str, str | bool]:
        return {"ok": True, "order": order.slug, "number": order.number, "title": order.title}

    app.include_router(ai_router)
    for router in routers:
        app.include_router(router)

    # 前端打包产物由后端托管（线上一个容器一道题）；开发时前端由 Vite 单独起，走代理。
    if order.frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=order.frontend_dist, html=True), name="frontend")
    return app


def sse_response(
    stream: TextStream, *, on_done: Callable[[str, Provenance], None] | None = None
) -> StreamingResponse:
    """把流式回答包装成 SSE。

    逐段发 ``{"delta": "..."}``，读完发一条 ``{"provenance": {...}}``，最后 ``[DONE]``。
    ``on_done(全文, 来源)`` 在完整答完后调用，用来把回答存库。

    流已经开始后出的错没法再改状态码，所以作为一条 ``{"error": {...}}`` 事件发给前端；
    前端没收到 ``[DONE]`` 就当作中断处理，不会把半句话当成完整回答。
    """

    def events() -> Iterator[str]:
        parts: list[str] = []
        try:
            for piece in stream:
                parts.append(piece)
                yield _event({"delta": piece})
            if on_done is not None:
                on_done("".join(parts), stream.provenance)
            yield _event({"provenance": stream.provenance.model_dump()})
        except LLMError as exc:
            log.warning("流式回答失败：%s", exc)
            yield _event({"error": {"code": exc.code, "message": str(exc)}})
        except Exception:
            log.exception("流式回答出错")
            yield _event({"error": {"code": "server_error", "message": "服务器出错了，请重试"}})
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _event(payload: dict[str, object]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _error(status: int, code: str, message: str) -> JSONResponse:
    """所有出错响应同一个形状，前端只需处理一种。"""
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(LLMError)
    async def _llm(_: Request, exc: LLMError) -> JSONResponse:
        log.warning("大模型错误：%s", exc)
        return _error(exc.status, exc.code, str(exc))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        return _error(422, "invalid_input", f"{where}: {first.get('msg', '输入不合法')}".lstrip(": "))
