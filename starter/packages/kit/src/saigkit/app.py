"""应用工厂：每道题用 create_app() 得到一个配置好的 FastAPI 应用。"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from saigkit.db import Base, make_engine, make_session_factory, sqlite_url
from saigkit.llm import LLM, LLMError, OpenAICompatLLM, TextStream
from saigkit.llm.calls import db_recorder
from saigkit.llm.calls import router as ai_router
from saigkit.order import Order
from saigkit.settings import Settings, get_settings

log = logging.getLogger("saigkit")


def create_app(
    order: Order,
    *,
    routers: Sequence[APIRouter],
    settings: Settings | None = None,
    llm: LLM | None = None,
    database_url: str | None = None,
) -> FastAPI:
    """组装一道题的后端。

    ``settings``、``llm``、``database_url`` 平时不用传；测试里传入替身和内存数据库。
    """
    settings = settings or get_settings()
    url = (
        database_url or settings.database_url or sqlite_url(settings.resolved_data_dir() / f"{order.slug}.db")
    )
    engine = make_engine(url)
    session_factory = make_session_factory(engine)
    owned_llm = OpenAICompatLLM(settings, recorder=db_recorder(session_factory)) if llm is None else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        Base.metadata.create_all(engine)
        log.info("#%s %s 已启动，数据库 %s", order.number, order.title, engine.url.render_as_string())
        yield
        if owned_llm is not None:
            owned_llm.close()
        engine.dispose()

    app = FastAPI(title=f"#{order.number} {order.title}", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.llm = llm or owned_llm
    app.state.order = order

    _install_error_handlers(app)

    @app.get("/api/health", tags=["运行状态"], summary="健康检查")
    def health() -> dict[str, str | bool]:
        return {"ok": True, "order": order.slug, "title": order.title}

    app.include_router(ai_router)
    for router in routers:
        app.include_router(router)

    # 前端打包产物由后端托管（线上一个容器一道题）；开发时前端由 Vite 单独起，走代理。
    if order.frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=order.frontend_dist, html=True), name="frontend")
    return app


def sse_response(stream: TextStream) -> StreamingResponse:
    """把流式回答包装成 SSE。

    逐段发 ``{"delta": "..."}``，读完发一条 ``{"provenance": {...}}``，最后 ``[DONE]``。
    流已经开始后出的错没法再改状态码，所以作为一条 ``{"error": {...}}`` 事件发给前端。
    """

    def events() -> Iterator[str]:
        try:
            for piece in stream:
                yield _event({"delta": piece})
            yield _event({"provenance": stream.provenance.model_dump()})
        except LLMError as exc:
            yield _event({"error": {"code": exc.code, "message": str(exc)}})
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
