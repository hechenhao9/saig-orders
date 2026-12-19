"""离线可用的接口文档页：/docs 用仓库自带的 Swagger UI（common/ui/swagger/，Apache-2.0），不依赖任何 CDN。

用法（四个后端引擎创建应用时）：
    app = FastAPI(title=..., docs_url=None, redoc_url=None)
    app.mount("/_ui", StaticFiles(directory=ROOT / "common" / "ui"), name="_ui")
    add_offline_docs(app)
"""
from __future__ import annotations


def add_offline_docs(app) -> None:
    from fastapi.openapi.docs import get_swagger_ui_html

    @app.get("/docs", include_in_schema=False)
    def offline_docs():
        return get_swagger_ui_html(
            openapi_url=app.openapi_url, title=f"{app.title} · 接口文档",
            swagger_js_url="/_ui/swagger/swagger-ui-bundle.js", swagger_css_url="/_ui/swagger/swagger-ui.css",
            swagger_favicon_url="/_ui/swagger/favicon-32x32.png")
