"""Tiny FastAPI scaffolding shared by every order's local app."""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .vision import ROOT

COMMON_STATIC = ROOT / "common" / "static"


def make_app(order_dir: Path, title: str) -> FastAPI:
    app = FastAPI(title=title)
    static = order_dir / "static"
    saves = order_dir / "saves"
    saves.mkdir(exist_ok=True)
    app.mount("/common", StaticFiles(directory=COMMON_STATIC), name="common")
    if (order_dir / "samples").exists():
        app.mount("/samples", StaticFiles(directory=order_dir / "samples"), name="samples")
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

    @app.get("/api/saves")
    def list_saves():
        return sorted(p.stem for p in saves.glob("*.json"))

    @app.get("/api/saves/{name}")
    def get_save(name: str):
        p = saves / f"{Path(name).name}.json"
        if not p.exists():
            raise HTTPException(404)
        return JSONResponse(json.loads(p.read_text("utf-8")))

    @app.post("/api/saves/{name}")
    def put_save(name: str, body: dict):
        safe = "".join(ch for ch in name if ch.isalnum() or ch in "-_") or "default"
        (saves / f"{safe}.json").write_text(json.dumps(body, ensure_ascii=False, indent=2), "utf-8")
        return {"ok": True, "name": safe}

    return app


def run(app: FastAPI, port: int, open_browser: bool = True):
    import os

    import uvicorn

    host = os.environ.get("SAIG_HOST", "127.0.0.1")  # set 0.0.0.0 to open it to phones on the same Wi-Fi
    open_browser = open_browser and host == "127.0.0.1"
    url = f"http://127.0.0.1:{port}/"
    print(f"\n  打开浏览器访问：{url}\n  （按 Ctrl+C 退出）\n")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=host, port=port, log_level="warning")
