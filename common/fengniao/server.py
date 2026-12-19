"""蜂鸟活动工作台: one local web app shared by #26–#29, all four on the same project data.

Pages: /plan (#26 方案)  /quote (#27 报价核算)  /site (#28 施工进度)  /m (#28 手机打卡)  /print (#29 印刷文件)
"""
from __future__ import annotations

import base64
import importlib
import io
import json
import os
import socket
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import catalog, drawing, planner, store, venue

HERE = Path(__file__).resolve().parent
STATIC = HERE / "frontend"
ROOT = HERE.parents[1]
# 每题页面在 orders/<题>/frontend/，共用样式与脚本（fn.css、fn.js）在 common/fengniao/frontend/
PAGES = {"plan": "26-event-plan/frontend/plan.html", "quote": "27-quote-check/frontend/quote.html",
         "site": "28-site-checkin/frontend/site.html", "m": "28-site-checkin/frontend/m.html", "print": "29-print-files/frontend/print.html"}
ROUTERS = ["routes_plan", "routes_quote", "routes_site", "routes_print"]


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"



def _install_ai(app, order):
    """右下角 AI 小标与 /api/ai/*（common/saig/llm.py）。"""
    import sys as _s
    from pathlib import Path as _P
    _c = str(_P(__file__).resolve().parents[1])
    if _c not in _s.path:
        _s.path.insert(0, _c)
    from saig import llm as _llm
    _llm.install(app, order)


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

def create_app(start: str = "plan", port: int = 8026) -> FastAPI:
    app = FastAPI(title="蜂鸟活动工作台", docs_url=None, redoc_url=None)
    app.mount("/_ui", StaticFiles(directory=ROOT / "common" / "ui"), name="_ui")  # 明暗主题 + 手机端适配
    _offline_docs(app)
    _install_ai(app, "26-29")
    app.state.port = port
    store.ensure_samples()
    app.mount("/fn", StaticFiles(directory=STATIC), name="fn")
    app.mount("/common", StaticFiles(directory=ROOT / "common" / "static"), name="common")

    @app.get("/")
    def index():
        return RedirectResponse(f"/{start}")

    for name, file in PAGES.items():
        def page(file=file):
            f = ROOT / "orders" / file
            if not f.exists():
                raise HTTPException(404, "页面还没做好")
            return FileResponse(f, headers={"Cache-Control": "no-store"})
        app.add_api_route(f"/{name}", page, methods=["GET"], include_in_schema=False)

    @app.get("/health")
    def health():
        from .fonts import font_path

        return {"ok": True, "app": "蜂鸟活动工作台", "font": bool(font_path()), "projects": len(store.list_projects())}

    @app.get("/api/info")
    def info():
        host = os.environ.get("SAIG_HOST", "127.0.0.1")
        ip = lan_ip() if host == "0.0.0.0" else "127.0.0.1"
        return {"lan_url": f"http://{ip}:{port}", "lan_open": host == "0.0.0.0", "port": port}

    # ---- prices (shared by #26 and #27)
    @app.get("/api/prices")
    def get_prices():
        return catalog.load_prices()

    @app.put("/api/prices")
    def put_prices(body: dict):
        try:
            from . import pricebook
            pricebook.backup("手动保存")
            return catalog.save_prices(body)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"价格表有误：{e}") from e

    @app.post("/api/prices/reset")
    def reset_prices():
        from . import pricebook
        pricebook.backup("恢复示例前")
        return catalog.reset_prices()

    # ---- 企业物料库：Excel/CSV 导入导出、版本备份与恢复
    @app.get("/api/prices.xlsx")
    def prices_xlsx():
        from . import pricebook
        return Response(pricebook.export_xlsx(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''%E7%89%A9%E6%96%99%E5%BA%93.xlsx"})

    @app.post("/api/prices/import")
    async def prices_import(file: UploadFile = File(...), mode: str = Form("merge"), apply: str = Form("0")):
        """先预览（apply=0）：读到多少行、哪些价格变了、新增了什么；apply=1 才保存（保存前自动备份上一版）。"""
        from . import pricebook
        data = await file.read()
        try:
            imp = pricebook.parse_file(data, file.filename or "")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"读不了这个价格表：{e}") from e
        new, summary = pricebook.merge(catalog.load_prices(), imp, replace=(mode == "replace"))
        summary.update(rows=len(imp["items"]), sheet=imp["sheet"], header_row=imp["header_row"],
                       mgmt_rate=new.get("mgmt_rate"), tax_rate=new.get("tax_rate"))
        if apply == "1":
            pricebook.backup("导入前")
            catalog.save_prices(new)
            summary["saved"] = True
        return summary

    @app.get("/api/prices/versions")
    def prices_versions():
        from . import pricebook
        return pricebook.versions()

    @app.post("/api/prices/restore/{name}")
    def prices_restore(name: str):
        from . import pricebook
        try:
            return pricebook.restore(name)
        except FileNotFoundError:
            raise HTTPException(404, "没有这个版本") from None

    # ---- venues and briefs
    @app.get("/api/venues")
    def venues():
        return [{k: v[k] for k in ("id", "name", "width", "depth", "height", "doors", "columns", "note", "brief")} for v in venue.SAMPLES.values()]

    @app.get("/api/venues/{vid}/plan.png")
    def venue_plan(vid: str):
        v = venue.SAMPLES.get(vid)
        if not v:
            raise HTTPException(404)
        return Response(venue.png_bytes(venue.draw_plan(v)), media_type="image/png")

    @app.post("/api/venues/detect")
    async def detect(file: UploadFile = File(...), width_mm: float = Form(0)):
        data = await file.read()
        try:
            det = venue.detect_plan(data, width_mm or None)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"识别失败：{e}") from e
        return det

    @app.post("/api/brief/parse")
    def parse(body: dict):
        return planner.ai_brief(body.get("text", ""))

    # ---- projects
    @app.get("/api/projects")
    def projects():
        return store.list_projects()

    @app.post("/api/projects")
    def create(body: dict):
        v = body.get("venue")
        if isinstance(v, str):
            s = venue.SAMPLES.get(v)
            if not s:
                raise HTTPException(404, "没有这个示例场地")
            v = {k: s[k] for k in ("id", "name", "width", "depth", "height", "doors", "columns", "note")}
        if not v or not v.get("width") or not v.get("depth"):
            raise HTTPException(400, "场地缺少长宽")
        if not v.get("doors"):
            raise HTTPException(400, "场地至少要有一个出入口")
        brief = body.get("brief") or planner.ai_brief(body.get("text", ""))
        p = store.create(v, brief, name=body.get("name"), slim=bool(body.get("slim")))
        if body.get("started"):
            p["timings"]["client_start"] = body["started"]
            store.save(p)
        return p

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        try:
            return store.load(pid)
        except KeyError:
            raise HTTPException(404, "项目不存在") from None

    @app.put("/api/projects/{pid}/points")
    def put_points(pid: str, body: dict):
        return store.update_points(pid, body.get("points", []))

    @app.put("/api/projects/{pid}/brief")
    def put_brief(pid: str, body: dict):
        """Change title/date/colours etc. and re-plan with the same venue (points are regenerated)."""
        p = store.load(pid)
        b = {**p["brief"], **{k: v for k, v in body.items() if k in ("title", "date", "colors", "style", "guests", "type", "budget_fen", "needs", "place")}}
        b = planner.complete_brief(b)
        plan = planner.make_plan(p["venue"], b)
        p.update(plan)
        p["brief"] = b
        return store.save(p)

    @app.post("/api/projects/{pid}/adjust")
    def adjust_project(pid: str, body: dict):
        """一句话改方案：apply=false 只预览（点位、座位、金额差、校验），apply=true 才保存；保存前的版本进撤销栈。"""
        from . import adjust
        try:
            p = store.load(pid)
        except KeyError:
            raise HTTPException(404, "项目不存在") from None
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "说一句要怎么改，例如：舞台往后移一米，加两个易拉宝")
        new, pv = adjust.preview(p, text)
        if pv["unknown"]:  # 规则没听懂的部分交给大模型改写成系统支持的说法，再走同一套规则（改动仍可预览、可撤销）
            alt = adjust.ai_rewrite(text)
            if alt and alt != text:
                new2, pv2 = adjust.preview(p, alt)
                if pv2["changed"] and len(pv2["unknown"]) < len(pv["unknown"]) + (0 if pv["changed"] else 1):
                    new, pv = new2, {**pv2, "ai_rewrite": alt}
        if body.get("apply"):
            if not pv["changed"]:
                raise HTTPException(400, "这句话里没有听懂要改什么：" + "；".join(pv["unknown"]))
            hist = p.get("history", [])
            snap = {k: v for k, v in p.items() if k != "history"}
            new["history"] = (hist + [{"ts": time.time(), "text": text, "snapshot": snap}])[-10:]
            new.setdefault("adjust_log", []).append({"ts": time.time(), "text": text, "ops": pv["ops"]})
            store.save(new)
            pv["project"] = new
        pv["undo_n"] = len((new if body.get("apply") else p).get("history", []))
        return pv

    @app.post("/api/projects/{pid}/undo")
    def undo_project(pid: str):
        p = store.load(pid)
        hist = p.get("history", [])
        if not hist:
            raise HTTPException(400, "没有可以撤销的改动")
        last = hist[-1]
        # 只恢复方案本身；撤销期间新增的现场打卡、照片、效果图都保留
        keys = ("brief", "points", "extras", "warnings", "stats", "checks", "bom", "quote", "log", "budget_advice")
        old = {**p, **{k: last["snapshot"][k] for k in keys if k in last["snapshot"]}}
        old["history"] = hist[:-1]
        old.setdefault("adjust_log", p.get("adjust_log", [])).append({"ts": time.time(), "text": "撤销：" + last["text"], "ops": []})
        store.save(old)
        return {"project": old, "undone": last["text"], "undo_n": len(old["history"])}

    @app.post("/api/projects/{pid}/slim")
    def slim(pid: str):
        p = store.load(pid)
        plan, dropped = planner.slim_to_budget(p["venue"], p["brief"])
        p.update(plan)
        return store.save(p)

    @app.delete("/api/projects/{pid}")
    def delete(pid: str):
        if pid.startswith("demo-"):
            raise HTTPException(400, "示例项目不能删除")
        store.delete(pid)
        return {"ok": True}

    @app.get("/api/projects/{pid}/history")
    def history(pid: str):
        """项目每次保存的时间、动作和报价总额（SQLite project_log 表）。"""
        return store.history(pid)

    @app.get("/api/projects/{pid}/plan.svg")
    def plan_svg(pid: str, keepout: int = 1):
        return Response(drawing.svg(store.load(pid), show_keepout=bool(keepout)), media_type="image/svg+xml")

    @app.get("/api/projects/{pid}/plan.png")
    def plan_png(pid: str, scale: float = 60):
        return Response(drawing.png_bytes(drawing.png(store.load(pid), px_per_m=min(max(scale, 20), 200))), media_type="image/png")

    @app.get("/api/projects/{pid}/plan.dxf")
    def plan_dxf(pid: str):
        p = store.load(pid)
        return Response(drawing.dxf(p), media_type="application/dxf",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(p['name'] + '_点位图.dxf')}"})

    @app.get("/api/projects/{pid}/art/{item_no}.png")
    def art_png(pid: str, item_no: str, px: int = 1200):
        try:
            return FileResponse(store.art_file(pid, item_no, min(max(px, 64), 4000)))
        except KeyError:
            raise HTTPException(404) from None

    @app.get("/api/projects/{pid}/point-art/{code}.png")
    def point_art(pid: str, code: str, px: int = 1200):
        f = store.art_for_point(pid, code, px)
        if not f:
            raise HTTPException(404, "这个点位没有印刷画面")
        return FileResponse(f)

    @app.post("/api/projects/{pid}/art/{item_no}")
    async def upload_art(pid: str, item_no: str, file: UploadFile = File(...)):
        """Designer's final art replaces the draft for this 物料编号 (used by 3D, #28 and #29)."""
        from PIL import Image

        p = store.load(pid)
        data = await file.read()
        try:
            Image.open(io.BytesIO(data)).verify()
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "不是图片文件") from None
        ext = Path(file.filename or "x.png").suffix.lower() or ".png"
        d = store.pdir(pid) / "art"
        d.mkdir(exist_ok=True)
        name = f"{item_no}_final{ext}"
        (d / name).write_bytes(data)
        p.setdefault("art_overrides", {})[item_no] = name
        store.save(p)
        return {"ok": True, "file": name}

    @app.get("/api/projects/{pid}/bom.xlsx")
    def bom_xlsx(pid: str):
        from . import xlsx

        p = store.load(pid)
        return Response(xlsx.bom_xlsx(p), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(p['name'] + '_物料清单.xlsx')}"})

    @app.get("/api/projects/{pid}/quote.xlsx")
    def quote_xlsx(pid: str):
        from . import xlsx

        p = store.load(pid)
        return Response(xlsx.quote_xlsx(p), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(p['name'] + '_报价单.xlsx')}"})

    for mod in ROUTERS:
        try:
            m = importlib.import_module(f"fengniao.{mod}")
        except ModuleNotFoundError as e:
            if e.name == f"fengniao.{mod}":
                continue
            raise
        app.include_router(m.router)
    return app


def _q(s: str) -> str:
    from urllib.parse import quote

    return quote(str(s).replace("/", "_"))


def save_data_url(data_url: str, path: Path) -> None:
    head, b64 = data_url.split(",", 1)
    path.write_bytes(base64.b64decode(b64))


def run(start: str, port: int):
    import webbrowser

    import uvicorn

    host = os.environ.get("SAIG_HOST", "127.0.0.1")  # 0.0.0.0 lets phones on the same Wi-Fi scan in (#28)
    app = create_app(start, port)
    url = f"http://127.0.0.1:{port}/{start}"
    print(f"\n  蜂鸟活动工作台已启动：{url}")
    if host == "0.0.0.0":
        print(f"  同一 Wi-Fi 的手机访问：http://{lan_ip()}:{port}/m")
    print("  （按 Ctrl+C 退出）\n")
    if host == "127.0.0.1" and os.environ.get("SAIG_NO_BROWSER") != "1":
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    import sys

    run(sys.argv[1] if len(sys.argv) > 1 else "plan", int(sys.argv[2]) if len(sys.argv) > 2 else 8026)
    _ = json
