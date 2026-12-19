"""离线可用的接口文档页：/docs 用仓库自带的 Swagger UI（common/ui/swagger/，Apache-2.0），不依赖任何 CDN。

用法（四个后端引擎创建应用时）：
    app = FastAPI(title=..., docs_url=None, redoc_url=None)
    app.mount("/_ui", StaticFiles(directory=ROOT / "common" / "ui"), name="_ui")
    add_offline_docs(app)
"""
from __future__ import annotations

from pathlib import Path

UI = Path(__file__).resolve().parent


def add_offline_docs(app) -> None:
    from fastapi.openapi.docs import get_swagger_ui_html

    @app.get("/docs", include_in_schema=False)
    def offline_docs():
        return get_swagger_ui_html(
            openapi_url=app.openapi_url, title=f"{app.title} · 接口文档",
            swagger_js_url="/_ui/swagger/swagger-ui-bundle.js", swagger_css_url="/_ui/swagger/swagger-ui.css",
            swagger_favicon_url="/_ui/swagger/favicon-32x32.png")

    # 浏览器会自动请求 /favicon.ico；没有这个文件时每个页面的控制台都会多一条 404 报错
    if not any(getattr(r, "path", None) == "/favicon.ico" for r in app.router.routes):
        from fastapi.responses import FileResponse

        @app.get("/favicon.ico", include_in_schema=False)
        def favicon():
            return FileResponse(UI / "favicon.ico", media_type="image/x-icon", headers={"Cache-Control": "max-age=86400"})
