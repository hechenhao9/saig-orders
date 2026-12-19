"""#17 端到端实测 + 5 张关键截图。

先启动：SHOP_DATA=/tmp/shop17 SHOP_ONLY=17 SHOP_NO_BROWSER=1 SHOP_PORT=8117 python orders/17-scan-order/backend/app.py
再运行：python tools/shot17.py [http://127.0.0.1:8117]
用真浏览器模拟“手机扫码 → 选菜 → 下单”和“后厨屏收单”，记录耗时写入 orders/17-scan-order/e2e_results.json。
"""
import json
import statistics
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8117"
ORDER = Path(__file__).resolve().parents[1] / "orders" / "17-scan-order"
OUT = ORDER / "screenshots"
OUT.mkdir(exist_ok=True)
PW = "1234"
TMP = Path("/tmp/shot17")
TMP.mkdir(exist_ok=True)


def side_by_side(left: Path, right: Path, out: Path, gap=24, bg=(250, 246, 239)):
    a, b = Image.open(left), Image.open(right)
    h = max(a.height, b.height)
    im = Image.new("RGB", (a.width + b.width + gap * 3, h + gap * 2), bg)
    im.paste(a, (gap, gap))
    im.paste(b, (a.width + gap * 2, gap))
    im.save(out)


with sync_playwright() as p:
    try:
        br = p.chromium.launch()
    except Exception:  # pip-upgraded Playwright without its own browser download
        br = p.chromium.launch(executable_path="/opt/pw-browsers/chromium", args=["--no-sandbox"])
    desk = br.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    r = desk.request.post(BASE + "/api/auth/login", data={"password": PW})
    assert r.ok, r.text()
    k = desk.new_page()
    k.goto(BASE + "/admin/kitchen")
    k.click("#gate")
    k.wait_for_selector("#live.on", timeout=10000)

    phone_ctx = dict(viewport={"width": 390, "height": 844}, device_scale_factor=1, is_mobile=True, has_touch=True,
                     user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) MicroMessenger/8.0")
    results = {"runs": []}

    # ---- E2E: 5 fast customers, each from "scan" (open page) to kitchen screen showing the order
    for i, (tbl, q) in enumerate([("A1", "一个人推荐一下"), ("A3", "两个人吃什么"), ("B2", "三个人，带小孩，60块以内"),
                                  ("A2", "一个人，不吃辣"), ("外卖窗口", "对鱼过敏，推荐一下")]):
        ph = br.new_context(**phone_ctx).new_page()
        t0 = time.time()
        ph.goto(f"{BASE}/m/?t={tbl}")
        ph.wait_for_selector("#list .it")
        ph.fill("#q", q)
        ph.click("#askbtn")
        ph.wait_for_selector("#ans .sg button")
        if ph.query_selector("#addall"):
            ph.click("#addall")
        else:
            ph.click("#ans .sg button[data-id]")
        ph.click("#go")
        ph.wait_for_selector("#confirm", state="visible")
        t_submit = time.time()
        ph.click("#submit")
        ph.wait_for_selector("#donesheet", state="visible")
        no = ph.inner_text("#dno")
        k.wait_for_function(f"[...document.querySelectorAll('.oc .no')].some(e=>e.textContent==='{no}')", timeout=60000, polling=20)
        t_k = time.time()
        bill = ph.inner_text("#dbill")
        results["runs"].append({"table": tbl, "ask": q, "no": no, "scan_to_kitchen_s": round(t_k - t0, 2),
                                "submit_to_kitchen_ms": round((t_k - t_submit) * 1000), "bill": bill})
        if i == 2:
            ph.screenshot(path=TMP / "done.png")
        ph.context.close()
    time.sleep(1.5)
    st = desk.request.get(BASE + "/api/admin/kitchen/stats").json()
    results["kitchen_stats"] = st
    results["scan_to_kitchen_avg_s"] = round(statistics.mean(r["scan_to_kitchen_s"] for r in results["runs"]), 2)
    results["scan_to_kitchen_max_s"] = max(r["scan_to_kitchen_s"] for r in results["runs"])

    # move one order along so the three columns are populated
    orders = desk.request.get(BASE + "/api/admin/orders?scope=active").json()
    desk.request.post(BASE + f"/api/admin/orders/{orders[0]['id']}/status", data={"status": "制作中"})
    desk.request.post(BASE + f"/api/admin/orders/{orders[1]['id']}/status", data={"status": "制作中"})
    desk.request.post(BASE + f"/api/admin/orders/{orders[1]['id']}/status", data={"status": "已出餐"})
    desk.request.post(BASE + f"/api/admin/orders/{orders[1]['id']}/paid", data={"paid": True})

    # ---- screenshot 1: phone page with ask & recommend
    ph = br.new_context(**phone_ctx).new_page()
    ph.goto(f"{BASE}/m/?t=A3")
    ph.wait_for_selector("#list .it")
    ph.fill("#q", "两个人，一个不吃辣，60块以内")
    ph.click("#askbtn")
    ph.wait_for_selector("#ans .sg")
    ph.click("#ans .sg button[data-id]")
    time.sleep(0.5)
    ph.screenshot(path=TMP / "ask.png")
    # scroll to the menu to show tags & steppers
    ph.evaluate("document.getElementById('sec-面').scrollIntoView()")
    time.sleep(0.4)
    ph.screenshot(path=TMP / "menu.png")
    side_by_side(TMP / "ask.png", TMP / "menu.png", OUT / "1_手机扫码点单页和问一问推荐.png")

    # ---- screenshot 2: confirm bill + done sheet with live status
    ph.evaluate("cart.clear(); render()")
    for name, n in (("鱼籽炸酱面", 2), ("卤蛋", 2), ("酸梅汤", 1)):
        for _ in range(n):
            ph.click(f"#list .it:has(.n:text-is('{name}')) .add")
    ph.click("#go")
    ph.wait_for_selector("#confirm", state="visible")
    ph.fill("#note", "一碗少放葱")
    time.sleep(0.3)
    ph.screenshot(path=TMP / "confirm.png")
    ph.click("#submit")
    ph.wait_for_selector("#donesheet", state="visible")
    oid = int(ph.get_attribute("#donesheet", "data-id"))
    time.sleep(0.8)
    desk.request.post(BASE + f"/api/admin/orders/{oid}/status", data={"status": "制作中"})
    ph.wait_for_function("document.querySelectorAll('#prog .on').length===2", timeout=5000)
    ph.screenshot(path=TMP / "done2.png")
    side_by_side(TMP / "confirm.png", TMP / "done2.png", OUT / "2_核对单逐项金额和后厨进度实时回传.png")

    # ---- screenshot 3: kitchen screen
    for o in desk.request.get(BASE + "/api/admin/orders?scope=active").json():
        if o["no"].endswith(("003", "004")):
            desk.request.post(BASE + f"/api/admin/orders/{o['id']}/status", data={"status": "已出餐"})
    k.reload()
    k.click("#gate")
    k.wait_for_selector("#live.on")
    time.sleep(1.2)
    # one more order arriving live to show the flash
    ph2 = br.new_context(**phone_ctx).new_page()
    ph2.goto(f"{BASE}/m/?t=B1")
    ph2.wait_for_selector("#list .it")
    for name in ("牛肉炸酱面", "素炸酱面", "凉拌黄瓜"):
        ph2.click(f"#list .it:has(.n:text-is('{name}')) .add")
    ph2.click("#go")
    ph2.fill("#note", "素面不要葱蒜")
    ph2.click("#submit")
    ph2.wait_for_selector("#donesheet", state="visible")
    time.sleep(1.0)
    k.screenshot(path=OUT / "3_后厨屏秒级收单_提示音语音播报_小票打印.png")

    # ---- screenshot 4: owner marks sold out + changes price → open phone updates instantly
    ph3 = br.new_context(**phone_ctx).new_page()
    ph3.goto(f"{BASE}/m/?t=A4")
    ph3.wait_for_selector("#list .it")
    for name in ("双份鱼籽炸酱面", "牛肉炸酱面", "酸梅汤"):
        ph3.click(f"#list .it:has(.n:text-is('{name}')) .add")
    ph3.click("#go")
    ph3.wait_for_selector("#confirm", state="visible")
    m = desk.new_page()
    m.set_viewport_size({"width": 1180, "height": 844})
    m.goto(BASE + "/admin/menu")
    m.wait_for_selector("#tb tr[data-id]")
    t0 = time.time()
    m.click("#tb tr:has(b:text-is('双份鱼籽炸酱面')) .sw span")
    ph3.wait_for_function("document.getElementById('warn').textContent.includes('卖完')", timeout=5000)
    sold_ms = round((time.time() - t0) * 1000)
    m.fill("#tb tr:has(b:text-is('牛肉炸酱面')) .price", "23")
    t0 = time.time()
    m.press("#tb tr:has(b:text-is('牛肉炸酱面')) .price", "Enter")
    ph3.wait_for_function("document.getElementById('bill').textContent.includes('¥23 × 1')", timeout=5000)
    price_ms = round((time.time() - t0) * 1000)
    results["soldout_to_phone_ms"], results["price_to_phone_ms"] = sold_ms, price_ms
    time.sleep(3.8)  # let the toasts fade
    m.screenshot(path=TMP / "menuadmin.png")
    ph3.screenshot(path=TMP / "phone_sync.png")
    side_by_side(TMP / "menuadmin.png", TMP / "phone_sync.png", OUT / "4_后台改价售罄_顾客页1秒内同步.png")
    # restore
    m.click("#tb tr:has(b:text-is('双份鱼籽炸酱面')) .sw span")
    m.fill("#tb tr:has(b:text-is('牛肉炸酱面')) .price", "22")
    m.press("#tb tr:has(b:text-is('牛肉炸酱面')) .price", "Enter")
    time.sleep(0.5)

    # ---- screenshot 5: elder mode + printable table QR cards
    ph4 = br.new_context(**phone_ctx).new_page()
    ph4.goto(f"{BASE}/m/?t=A2")
    ph4.wait_for_selector("#list .it")
    ph4.click("#elderbtn")
    time.sleep(0.4)
    ph4.screenshot(path=TMP / "elder1.png")
    ph4.click("#recone")
    ph4.wait_for_selector("#confirm", state="visible")
    time.sleep(0.5)
    ph4.screenshot(path=TMP / "elder2.png")
    side_by_side(TMP / "elder1.png", TMP / "elder2.png", TMP / "elder.png", gap=16)
    t = desk.new_page()
    t.set_viewport_size({"width": 900, "height": 844})
    t.goto(BASE + "/admin/tables")
    t.wait_for_selector(".tc img")
    time.sleep(0.8)
    t.screenshot(path=TMP / "tables.png")
    side_by_side(TMP / "elder.png", TMP / "tables.png", OUT / "5_长辈模式大字读菜单一键推荐_桌码打印.png")

    # admin home (not one of the 5, used in README check)
    h = desk.new_page()
    h.goto(BASE + "/admin")
    time.sleep(1.2)
    h.screenshot(path=TMP / "home.png", full_page=True)
    br.close()

(ORDER / "e2e_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
print(json.dumps({k: v for k, v in results.items() if k != "runs"}, ensure_ascii=False, indent=1))
for r in results["runs"]:
    print(r["table"], r["no"], r["scan_to_kitchen_s"], "s", r["submit_to_kitchen_ms"], "ms")
