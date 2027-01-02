"""把这道题的各部分装成一个应用。入口（main.py）和测试用的是同一个 ``build``。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from order11.a2a_jsonrpc import router as jsonrpc_router
from order11.a2a_routes import error_response
from order11.a2a_routes import router as a2a_router
from order11.a2a_service import A2AError
from order11.models import Base
from order11.routes import public, router
from order11.runtime import install
from saigkit import Order, create_app

ORDER_ROOT = Path(__file__).resolve().parents[2]
MAX_BODY = 64 * 1024


def build(**overrides: Any) -> FastAPI:
    """``overrides`` 原样传给 ``create_app``（测试里换成内存数据库和大模型替身）。"""
    app = create_app(
        Order.load(ORDER_ROOT),
        routers=[router, public, a2a_router, jsonrpc_router],
        metadata=Base.metadata,
        on_startup=install,
        on_shutdown=lambda app: app.state.runtime.shutdown(),
        **overrides,
    )
    default_invalid = app.exception_handlers[RequestValidationError]

    @app.middleware("http")
    async def _body_limit(request: Request, call_next: Any) -> Response:
        """请求体上限 64 KB：一张任务卡加一份授权书不到 2 KB，再大的不是正常消息，不读进内存。"""
        if request.method in ("POST", "PUT", "PATCH"):
            declared = request.headers.get("content-length", "")
            chunked = "chunked" in request.headers.get("transfer-encoding", "").lower()
            too_big = declared.isdigit() and int(declared) > MAX_BODY
            if too_big or chunked or (declared and not declared.isdigit()):
                status = 413 if too_big else 411
                said = (
                    f"请求体不能超过 {MAX_BODY // 1024} KB"
                    if too_big
                    else "请带上 Content-Length，不收分块上传"
                )
                if "/a2a/" in request.url.path:
                    return error_response(A2AError(status, "INVALID_ARGUMENT", said))
                return JSONResponse({"code": "body_not_accepted", "message": said}, status_code=status)
        response: Response = await call_next(request)
        return response

    @app.exception_handler(A2AError)
    async def _a2a(_: Request, exc: A2AError) -> JSONResponse:
        return error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError) -> Response:
        """A2A 接口的格式错误也按 A2A 的错误格式回；本站页面的接口保持模板的格式。"""
        if not request.url.path.startswith(f"{request.scope.get('root_path', '')}/a2a/"):
            result = default_invalid(request, exc)
            return await result if hasattr(result, "__await__") else result
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(part) for part in first.get("loc", ()))
        return error_response(
            A2AError(400, "INVALID_ARGUMENT", f"请求格式不对：{where} {first.get('msg', '')}".strip())
        )

    return app
