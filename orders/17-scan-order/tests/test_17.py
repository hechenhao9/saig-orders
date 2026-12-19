"""#17 自测：金额与菜单完全一致、改价/售罄拦截、权限、问一问、后厨推送延迟。

运行：python -m pytest orders/17-scan-order/tests -q
"""
import json
import os
import random
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(ROOT / "orders" / "17-scan-order"))
os.environ["SHOP_ONLY"] = "17"
os.environ["SHOP_ORDER_RATE"] = "1000000"  # one test client sends every order

from fastapi.testclient import TestClient  # noqa: E402

from shop import db  # noqa: E402

RESULTS = {}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db.use(tmp_path_factory.mktemp("shop") / "shop.db")
    from shop.app import create_app

    app = create_app()
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"password": "1234"}).status_code == 200
    c.app_ref = app
    return c


def anon(client):
    return TestClient(client.app_ref)


def test_owner_pages_need_login(client):
    a = anon(client)
    assert a.get("/admin/kitchen", follow_redirects=False).status_code == 303
    assert a.get("/api/admin/orders").status_code == 401
    assert a.post("/api/admin/menu/1", json={"price": 1}).status_code == 401
    assert a.get("/api/m/menu?t=A1").status_code == 200  # customers need no login


def test_1000_random_carts_exact_totals(client):
    menu = client.get("/api/m/menu?t=A1").json()["menu"]
    rng = random.Random(17)
    ok = 0
    for i in range(1000):
        picks = rng.sample(menu, rng.randint(1, 6))
        items = [{"id": m["id"], "qty": rng.randint(1, 5), "price": m["price"]} for m in picks]
        expect = sum(m["price"] * it["qty"] for m, it in zip(picks, items))
        # a tampered phone price must never change what is charged
        if i % 5 == 0:
            items[0]["price"] = None
        r = client.post("/api/m/order", json={"table": rng.choice(["A1", "A2", "B1", "外卖窗口"]), "items": items},
                        headers={"x-test": str(i)})
        o = r.json()
        line_sum = sum(x["price"] * x["qty"] for x in o["items"])
        assert o["total"] == expect == line_sum and o["pay"] == expect
        ok += 1
    RESULTS["random_carts_exact"] = f"{ok}/1000"


def test_price_and_soldout_changes_are_caught(client):
    m = client.get("/api/m/menu?t=A1").json()["menu"]
    a, b = m[0], m[2]
    client.post(f"/api/admin/menu/{a['id']}", json={"price": a["price"] + 100})
    r = client.post("/api/m/order", json={"table": "A1", "items": [{"id": a["id"], "qty": 1, "price": a["price"]}]})
    assert r.status_code == 409
    ch = r.json()["detail"]["changes"][0]
    assert ch["kind"] == "改价" and ch["new"] == a["price"] + 100
    client.post(f"/api/admin/menu/{b['id']}", json={"sold_out": 1})
    r = client.post("/api/m/order", json={"table": "A1", "items": [{"id": b["id"], "qty": 1, "price": b["price"]}]})
    assert r.status_code == 409 and r.json()["detail"]["changes"][0]["kind"] == "售罄"
    # after refreshing, the new price is charged exactly
    r = client.post("/api/m/order", json={"table": "A1", "items": [{"id": a["id"], "qty": 2, "price": a["price"] + 100}]})
    assert r.status_code == 200 and r.json()["pay"] == (a["price"] + 100) * 2
    client.post(f"/api/admin/menu/{a['id']}", json={"price": a["price"]})
    client.post(f"/api/admin/menu/{b['id']}", json={"sold_out": 0})


def test_bad_input(client):
    assert client.post("/api/m/order", json={"table": "Z9", "items": [{"id": 1, "qty": 1}]}).status_code == 400
    assert client.post("/api/m/order", json={"table": "A1", "items": []}).status_code == 400
    assert client.post("/api/m/order", json={"table": "A1", "items": [{"id": 1, "qty": 99}]}).status_code == 400
    assert client.post(f"/api/admin/menu/1", json={"price": 0}).status_code == 400


def test_member_hook_discount_and_events(client):
    seen = []
    db.on("order_created", lambda o: seen.append(o["id"]))
    tok = "t-test"
    db.x("INSERT INTO members(nickname,token,status,join_ts,consent) VALUES('测',?, '会员', ?, '{}')", tok, time.time())

    def adjust(mem, code, pts, subtotal):
        if code == "BAD":
            raise ValueError("券不能用")
        return {"discount": 500, "coupon_id": None, "points_used": 0, "lines": ["测试券 -5 元"]}

    db.HOOKS["price_adjust"] = adjust
    try:
        r = client.post("/api/m/order", json={"table": "A1", "items": [{"id": 1, "qty": 1}], "member_token": tok,
                                              "coupon_code": "OK"})
        o = r.json()
        assert o["discount"] == 500 and o["pay"] == o["total"] - 500 and o["member_id"]
        assert o["id"] in seen
        r = client.post("/api/m/order", json={"table": "A1", "items": [{"id": 1, "qty": 1}], "member_token": tok,
                                              "coupon_code": "BAD"})
        assert r.status_code == 400
    finally:
        db.HOOKS.pop("price_adjust", None)


def test_chat_answers_from_menu(client):
    def ask(q):
        return client.post("/api/m/chat", json={"q": q}).json()

    r = ask("三个人，带小孩，60块以内")
    assert r["total"] <= 6000 and sum(s["qty"] for s in r["suggest"] if "面" in s["name"]) == 3
    assert any("儿童" in s["name"] for s in r["suggest"])
    r = ask("对鱼过敏，推荐一下")
    menu = {m["id"]: m for m in db.menu()}
    assert all("鱼" not in menu[s["id"]]["allergens"] for s in r["suggest"])
    r = ask("两个人，素的")
    assert all(menu[s["id"]]["veg"] for s in r["suggest"])
    assert "22" in ask("牛肉面多少钱")["text"]
    client.post("/api/admin/menu/1", json={"sold_out": 1})
    r = ask("一个人推荐一下")
    assert all(s["id"] != 1 for s in r["suggest"])
    assert "卖完" in ask("鱼籽炸酱面多少钱")["text"]
    client.post("/api/admin/menu/1", json={"sold_out": 0})
    for q in ["最好吃的是什么", "推荐", "有什么", "两个人吃什么"]:
        assert not any(w in ask(q)["text"] for w in ("最", "第一", "正宗"))


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_kitchen_push_latency(client):
    """Real server + real SSE connection: time from POST /api/m/order until the kitchen stream has the order."""
    import httpx
    import uvicorn

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(client.app_ref, host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    base = f"http://127.0.0.1:{port}"
    cookies = dict(client.cookies)
    got: dict[int, float] = {}
    stop = threading.Event()

    def reader():
        with httpx.stream("GET", base + "/api/admin/kitchen/stream", cookies=cookies, timeout=30) as r:
            for line in r.iter_lines():
                if stop.is_set():
                    break
                if line.startswith("data:"):
                    m = json.loads(line[5:])
                    if m["kind"] == "new_order":
                        got[m["order"]["id"]] = time.perf_counter()

    def phone():  # 60 phones keep the order page open at the same time
        try:
            with httpx.stream("GET", base + "/api/m/stream", timeout=30) as r:
                for _ in r.iter_lines():
                    if stop.is_set():
                        break
        except Exception:
            pass

    for _ in range(60):
        threading.Thread(target=phone, daemon=True).start()
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    time.sleep(2.0)  # let 60 phones + the kitchen screen finish connecting
    lat = []
    with httpx.Client(base_url=base) as h:
        for i in range(30):
            t0 = time.perf_counter()
            o = h.post("/api/m/order", json={"table": "A2", "items": [{"id": 1, "qty": 1}]}).json()
            for _ in range(400):
                if o["id"] in got:
                    break
                time.sleep(0.005)
            lat.append((got[o["id"]] - t0) * 1000)
    stop.set()
    server.should_exit = True
    lat.sort()
    RESULTS["push_latency_ms"] = {"n": len(lat), "open_phone_streams": 60, "median": round(lat[len(lat) // 2], 1), "max": round(lat[-1], 1)}
    assert lat[-1] < 1000


def teardown_module(_):
    out = ROOT / "orders" / "17-scan-order" / "test_results.json"
    out.write_text(json.dumps(RESULTS, ensure_ascii=False, indent=2), "utf-8")


def test_owner_uploads_dish_photo_and_phone_sees_it(client):
    """店主传菜品照片：去 EXIF、裁成 800×600，顾客菜单带图片地址；删除后消失。"""
    import io
    from PIL import Image
    buf = io.BytesIO()
    im = Image.new("RGB", (1600, 1600), (200, 120, 60))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # 相机厂商，代表原图带 EXIF
    im.save(buf, "JPEG", exif=exif)
    iid = client.get("/api/m/menu").json()["menu"][0]["id"]
    r = client.post(f"/api/admin/menu/{iid}/photo", files={"file": ("a.jpg", buf.getvalue(), "image/jpeg")})
    assert r.status_code == 200, r.text
    m = {x["id"]: x for x in client.get("/api/m/menu").json()["menu"]}
    url = m[iid]["photo"]
    assert url.startswith(f"/m/photo/{iid}.jpg")
    got = Image.open(io.BytesIO(client.get(url).content))
    assert got.size == (800, 600) and not got.getexif()
    assert client.post(f"/api/admin/menu/{iid}/photo", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 400
    assert client.delete(f"/api/admin/menu/{iid}/photo").status_code == 200
    assert {x["id"]: x for x in client.get("/api/m/menu").json()["menu"]}[iid]["photo"] == ""
