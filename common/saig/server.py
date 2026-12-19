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



def _offline_docs(app):
    """共用界面层的后端部分（common/ui/）：离线接口文档页 /docs、本机语音合成 /api/tts。"""
    import importlib.util

    def load(name):
        spec = importlib.util.spec_from_file_location(f"saig_ui_{name}", ROOT / "common" / "ui" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    load("apidocs").add_offline_docs(app)
    load("tts").add_tts(app)

def make_app(order_dir: Path, title: str) -> FastAPI:
    app = FastAPI(title=title, docs_url=None, redoc_url=None)
    app.mount("/_ui", StaticFiles(directory=ROOT / "common" / "ui"), name="_ui")  # 明暗主题 + 手机端适配
    _offline_docs(app)
    num = order_dir.name.split("-", 1)[0]
    if num.isdigit() and int(num) >= 11:  # 非公安题：右下角 AI 小标与 /api/ai/*
        from . import llm
        llm.install(app, num)
    static = order_dir / "frontend" if (order_dir / "frontend").exists() else order_dir / "static"  # 前端页面目录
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


def add_warmup(app: FastAPI, warmup) -> None:
    """Load the models in the background at start-up and report progress at GET /api/warm.

    The server answers at once; the page shows "模型预热中" until `ready` so nobody waits on a silent first click.
    """
    import threading
    import time

    state = {"ready": False, "seconds": None, "error": None, "t0": time.time()}

    def work():
        try:
            warmup()
        except Exception as e:  # a failed warm-up must not block the page: the first request loads what is missing
            state["error"] = f"{type(e).__name__}: {e}"
        state["seconds"] = round(time.time() - state["t0"], 1)
        state["ready"] = True

    def start():
        state["t0"] = time.time()
        threading.Thread(target=work, daemon=True).start()

    app.router.on_startup.append(start)

    @app.get("/api/warm")
    def warm():
        return {**state, "elapsed": round(time.time() - state["t0"], 1)}


def add_ops_routes(app: FastAPI, order_no: str) -> None:
    """Routes every public-safety app shares: /health, alert ledger (+CSV), review and snapshots."""
    import csv
    import io
    import os
    import sys
    import time

    from fastapi.responses import Response

    from . import db

    def fmt(ts):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""

    @app.get("/health")
    def health():
        sys.path.insert(0, str(ROOT / "tools"))
        from check_models import check  # noqa: PLC0415

        problems = check()
        return {"ok": not problems, "order": order_no, "production": os.environ.get("SAIG_PRODUCTION") == "1",
                "models_ok": not problems, "model_problems": problems}

    @app.get("/api/alerts")
    def alerts():
        return db.list_alerts(50, order_no=order_no)

    @app.post("/api/alerts/{aid}")
    def review(aid: int, body: dict):
        db.review(aid, body.get("status", "确认"), body.get("note", ""))
        return {"ok": True}

    @app.get("/api/alerts.csv")
    def alerts_csv():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["编号", "时间", "摄像头", "等级", "内容", "复核状态", "复核人", "复核时间", "备注"])
        for a in db.list_alerts(10000, order_no=order_no):
            w.writerow([a["id"], fmt(a["ts"]), a["camera"], a["level"], a["title"], a["status"], a["reviewer"],
                        fmt(a["reviewed_ts"]), a["note"]])
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=saig{order_no}_alerts.csv"})

    @app.get("/snap/{name}")
    def snap(name: str):
        p = db.SNAP / Path(name).name
        if not p.exists():
            raise HTTPException(404)
        return FileResponse(p)
