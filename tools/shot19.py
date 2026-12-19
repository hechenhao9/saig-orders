"""Take the 5 key screenshots for #19 (needs the shop running, e.g. SHOP_PORT=8119 python orders/19-review-reply/backend/app.py)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "19-review-reply" / "screenshots"
OUT.mkdir(exist_ok=True)
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8119"
PW = sys.argv[2] if len(sys.argv) > 2 else "1234"

with sync_playwright() as p:
    try:
        b = p.chromium.launch()
    except Exception:  # Playwright version without its own browser: use the preinstalled Chromium
        b = p.chromium.launch(executable_path="/opt/pw-browsers/chromium", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, locale="zh-CN")
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.accept())
    pg.request.post(BASE + "/api/auth/login", data={"password": PW})
    pg.request.post(BASE + "/api/admin/reviews/demo", data={})
    pg.goto(BASE + "/admin/reviews")
    pg.wait_for_selector(".rv")
    pg.click("#filters button[data-f='全部']")
    time.sleep(1.2)
    pg.click(".rv.l-好评")
    time.sleep(1.2)
    pg.screenshot(path=OUT / "1_读入评价自动分好评中评差评.png")

    # 2 a new urgent bad review arrives while the owner is on the page
    pg.click("#filters button[data-f='待回复']")
    time.sleep(0.8)
    pg.request.post(BASE + "/api/admin/reviews/add", data={"text": "吃到面里有一小块塑料片，差点咽下去，太危险了", "stars": 1, "platform": "饿了么", "nickname": "林**"})
    pg.wait_for_selector("#rv-alerts a", timeout=15000)
    time.sleep(1.5)
    pg.screenshot(path=OUT / "2_新差评即时弹窗提醒.png")

    # 3 draft for a delivery complaint: quotes the customer and lists concrete fixes; switch tone
    pg.evaluate("document.querySelectorAll('#rv-alerts a').forEach(a=>a.remove())")
    pg.click("#filters button[data-f='差评']")
    time.sleep(1)
    el = pg.locator(".rv", has_text="面全坨了").first
    el.click()
    pg.wait_for_function("document.querySelector('#reply') && document.querySelector('#reply').value.length > 10")
    time.sleep(0.8)
    pg.screenshot(path=OUT / "3_回复引用原话并给出具体改进.png")

    # 4 the owner pastes the customer's phone into the reply: blocked
    pg.locator(".rv", has_text="不要香菜").first.click()
    pg.wait_for_function("document.querySelector('#reply') && document.querySelector('#reply').value.length > 10")
    pg.fill("#reply", pg.input_value("#reply") + "您的电话 13812345678 我们已记下，会打给您。")
    pg.dispatch_event("#reply", "input")
    time.sleep(1.5)
    pg.screenshot(path=OUT / "4_回复里有顾客电话会被拦住.png")

    # 5 owner confirms one reply; it is marked replied with the wait time, stats update
    pg.locator(".rv", has_text="酱特别咸").first.click()
    pg.wait_for_function("document.querySelector('#reply') && document.querySelector('#reply').value.length > 10")
    time.sleep(0.5)
    with ctx.expect_page(timeout=5000) as _pop:
        pg.click("#b-send")
    try:
        _pop.value.close()
    except Exception:
        pass
    time.sleep(1.2)
    pg.click("#filters button[data-f='已回复']")
    time.sleep(1)
    pg.locator(".rv", has_text="酱特别咸").first.click()
    time.sleep(1)
    pg.evaluate("window.scrollTo(0, 0)")
    pg.screenshot(path=OUT / "5_店主确认后才发出并统计回复用时.png")
    b.close()
print("ok", OUT)
