"""One local web app for the whole shop: customers' phones, the kitchen screen and the owner's back office.

Every order directory orders/17-…/ to orders/21-…/ contributes a `backend/routes.py` with an APIRouter named `router`
(and a frontend/ folder served at /o/<NN>/). This file wires them together, adds the owner login and serves
shared assets, so all five tools read and write the same data/shop.db.

Customer pages  /m/...   (no login: scan the table QR code)
Owner pages     /admin/... and /api/admin/...  (owner password; nobody else on the Wi-Fi can open them)
"""
from __future__ import annotations

import importlib.util
import os
import socket
import sys
import time
import webbrowser
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ORDERS = ROOT / "orders"
COOKIE = "shop_owner"
SESSION_DAYS = 30

MODULES = [  # number, short title, owner entry page
    ("17", "扫码点单", "/admin/kitchen"),
    ("18", "语音记账", "/admin/ledger"),
    ("19", "评价回复", "/admin/reviews"),
    ("20", "海报图文", "/admin/posters"),
    ("21", "会员复购", "/admin/members"),
]


def is_owner(request: Request) -> bool:
    v = db.unsign(request.cookies.get(COOKIE, ""))
    if not v or not v.startswith("owner:"):
        return False
    try:
        return time.time() - float(v.split(":")[1]) < SESSION_DAYS * 86400
    except ValueError:
        return False


def owner(request: Request) -> bool:
    """Dependency for owner-only API routes."""
    if not is_owner(request):
        raise HTTPException(401, "请先用店主密码登录")
    return True


def owner_page(request: Request, file: Path):
    if not is_owner(request):
        return RedirectResponse(f"/login?next={request.url.path}", status_code=303)
    return FileResponse(file, headers={"Cache-Control": "no-store"})


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def public_base(request: Request | None = None) -> str:
    """Address printed on table QR codes: the owner can set it (e.g. a domain); default is this PC's LAN IP."""
    b = (db.get("public_base") or "").rstrip("/")
    if b:
        return b
    port = os.environ.get("SHOP_PORT") or (request.url.port if request else 8017) or 8017
    return f"http://{lan_ip()}:{port}"


def _load_routes(app: FastAPI) -> list[str]:
    loaded = []
    only = [n.strip() for n in os.environ.get("SHOP_ONLY", "").split(",") if n.strip()]
    for d in sorted(ORDERS.glob("[12][0-9]-*")):
        num = d.name[:2]
        if num not in {m[0] for m in MODULES} or (only and num not in only):
            continue
        if (d / "frontend").exists():
            app.mount(f"/o/{num}", StaticFiles(directory=d / "frontend"), name=f"o{num}")
        rp = d / "backend" / "routes.py"
        if rp.exists():
            sys.path.insert(0, str(d))
            try:
                spec = importlib.util.spec_from_file_location(f"shop_routes_{num}", rp)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                app.include_router(mod.router)
                loaded.append(num)
            except Exception as e:  # a broken module must not take the whole shop down
                import traceback
                traceback.print_exc()
                print(f"  [警告] #{num} 模块没有加载：{e}")
    return loaded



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

def create_app() -> FastAPI:
    db.init()
    app = FastAPI(title="陶仙居小店后台", docs_url=None, redoc_url=None)
    app.mount("/_ui", StaticFiles(directory=ROOT / "common" / "ui"), name="_ui")  # 明暗主题 + 手机端适配
    _offline_docs(app)
    _install_ai(app, "17-21")
    app.mount("/shop", StaticFiles(directory=HERE / "frontend"), name="shop")
    pages = HERE / "frontend"
    api = APIRouter()

    @api.get("/login")
    def login_page():
        return FileResponse(pages / "login.html", headers={"Cache-Control": "no-store"})

    @api.get("/api/auth/state")
    def auth_state(request: Request):
        return {"has_owner": db.owner_exists(), "owner": is_owner(request), "shop": db.shop()["name"]}

    @api.post("/api/auth/login")
    def do_login(body: dict):
        pw = str(body.get("password", ""))
        if not db.owner_exists():
            try:
                db.set_owner_password(pw)
            except ValueError as e:
                raise HTTPException(400, str(e))
        elif not db.check_owner_password(pw):
            time.sleep(0.6)
            raise HTTPException(403, "密码不对")
        r = JSONResponse({"ok": True})
        r.set_cookie(COOKIE, db.sign(f"owner:{time.time()}"), max_age=SESSION_DAYS * 86400, httponly=True,
                     samesite="lax")
        return r

    @api.post("/api/auth/logout")
    def logout():
        r = JSONResponse({"ok": True})
        r.delete_cookie(COOKIE)
        return r

    @api.post("/api/admin/password", dependencies=[Depends(owner)])
    def change_pw(body: dict):
        if not db.check_owner_password(str(body.get("old", ""))):
            raise HTTPException(403, "原密码不对")
        db.set_owner_password(str(body.get("new", "")))
        return {"ok": True}

    @api.get("/")
    def home(request: Request):
        return RedirectResponse("/admin" if is_owner(request) or not db.owner_exists() else "/login?next=/admin")

    @api.get("/admin")
    def admin_home(request: Request):
        return owner_page(request, pages / "admin.html")

    @api.get("/api/admin/overview", dependencies=[Depends(owner)])
    def overview():
        day0 = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        o = db.q1("SELECT COUNT(*) n, COALESCE(SUM(pay),0) s FROM orders WHERE created_ts>=? AND status!='已取消'", day0)
        pend = db.q1("SELECT COUNT(*) n FROM orders WHERE status IN ('待制作','制作中')")
        return {"shop": db.shop(), "modules": [{"no": n, "title": t, "url": u} for n, t, u in MODULES
                                               if any(ORDERS.glob(f"{n}-*/backend/routes.py"))],
                "today_orders": o["n"], "today_sales": o["s"], "pending": pend["n"],
                "members": db.q1("SELECT COUNT(*) n FROM members WHERE status='会员'")["n"],
                "sold_out": [m["name"] for m in db.menu() if m["sold_out"]],
                "public_base": public_base(), "lan": lan_ip()}

    @api.get("/api/admin/shop", dependencies=[Depends(owner)])
    def get_shop():
        return {**db.shop(), "public_base": db.get("public_base") or ""}

    @api.post("/api/admin/shop", dependencies=[Depends(owner)])
    def put_shop(body: dict):
        cur = db.get("shop", {}) or {}
        for k in db.SHOP_DEFAULT:
            if k in body:
                cur[k] = body[k]
        db.put("shop", cur)
        if "public_base" in body:
            db.put("public_base", str(body["public_base"]).strip())
        return db.shop()

    app.include_router(api)
    app.state.modules = _load_routes(app)
    return app


def serve(order_no: str = "17", open_path: str = "/admin") -> None:
    """Start the shop on port 80<NN>. Phones on the same Wi-Fi reach it at http://<this PC's IP>:<port>/."""
    import uvicorn

    port = int(os.environ.get("SHOP_PORT") or f"80{order_no}")
    os.environ["SHOP_PORT"] = str(port)
    host = os.environ.get("SHOP_HOST", "0.0.0.0")
    app = create_app()
    url = f"http://127.0.0.1:{port}{open_path}"
    print(f"\n  店主后台（本机）：{url}")
    print(f"  同一 Wi-Fi 的手机扫码点单地址：http://{lan_ip()}:{port}/m/?t=A1")
    print("  （按 Ctrl+C 退出；数据保存在 data/shop.db）\n")
    if os.environ.get("SHOP_NO_BROWSER") != "1":
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=host, port=port, log_level="warning")
