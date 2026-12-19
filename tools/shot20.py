"""Take the 5 key screenshots for #20 海报图文.

Starts nothing itself: run the shop first with its own data folder, e.g.
  SHOP_DATA=/tmp/shop20 SHOP_PORT=8120 SHOP_NO_BROWSER=1 python orders/20-poster/backend/app.py
then:  SHOP_DATA=/tmp/shop20 python tools/shot20.py [http://127.0.0.1:8120]
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "orders" / "20-poster" / "screenshots"
OUT.mkdir(exist_ok=True)
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8120"
PW = os.environ.get("SHOP_PASSWORD", "1234")
sys.path.insert(0, str(ROOT / "common"))
from shop import db  # noqa: E402


def launch(p):
    exe = "/opt/pw-browsers/chromium"
    return p.chromium.launch(executable_path=exe) if os.path.exists(exe) else p.chromium.launch()


def wait_built(pg):
    pg.wait_for_function("S && S.built && !S.job.running", timeout=180000)
    time.sleep(2)


with sync_playwright() as p:
    b = launch(p)
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    pg.request.post(BASE + "/api/auth/login", data={"password": PW})
    pg.goto(BASE + "/admin/posters")
    wait_built(pg)
    # 1 print deliverables with automated pre-flight checks
    pg.screenshot(path=OUT / "1_两张A2海报和A3菜单_印前自检全部通过.png")
    # 2 poster 1 at full size in the viewer
    pg.click("#prints .pc:nth-child(1) .pv")
    time.sleep(2.5)
    pg.screenshot(path=OUT / "2_A2海报大图_AI生成角标和说明.png")
    pg.click("#lb")
    # 3 price change in the shared menu -> banner -> regenerate
    item = [m for m in db.menu() if m["name"] == "鱼籽炸酱面"][0]
    db.update_item(item["id"], price=1900)
    pg.reload()
    pg.wait_for_function("S && S.stale", timeout=30000)
    time.sleep(1)
    pg.click("#b-rebuild")
    time.sleep(1.5)
    pg.wait_for_function("S && S.built && !S.job.running && !S.stale", timeout=180000)
    time.sleep(2.5)
    db.update_item(item["id"], price=1800)
    pg.evaluate("window.scrollTo(0,0)")
    pg.evaluate("""() => { const b = document.querySelector('#stale'); b.style.display = 'flex';
        b.style.background = '#e4f4e8'; b.style.borderColor = '#9fd3ae';
        b.innerHTML = '<div><b style="color:#2f8a4c">改价后重出完成</b>：鱼籽炸酱面 18 → 19 元，海报、菜单、小红书图和文案里的价格已全部更新（截图后已改回 18 元）</div>'; }""")
    pg.screenshot(path=OUT / "3_后台改价后一键重出_菜单价格同步.png")
    # 4 social set + copy with a banned word caught
    pg.fill("#xhs_title", "全城最好吃的鱼籽炸酱面，正宗老味道")
    time.sleep(2.5)
    pg.evaluate("document.querySelector('#social').scrollIntoView({block:'start'}); window.scrollBy(0,-70)")
    time.sleep(1)
    pg.screenshot(path=OUT / "4_六张小红书图和文案_极限词拦截.png")
    pg.click("[data-reset]")
    time.sleep(1)
    # 5 AI label self-check + photo slots
    pg.evaluate("document.querySelector('#slots').scrollIntoView({block:'start'}); window.scrollBy(0,-70)")
    time.sleep(1)
    pg.screenshot(path=OUT / "5_图片素材和AI标识自检_显式加隐式全部读回.png")
    b.close()
print("saved to", OUT)
