"""Take the 5 key screenshots for #23 (needs the app running on 127.0.0.1:8023).

python tools/shot23.py [chrome_path]
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "23-oldstreet-guide" / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8023"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def ask(pg, q):
    n = pg.locator(".a").count()
    pg.fill("#q", q)
    pg.click("#go")
    pg.wait_for_function(f"document.querySelectorAll('.a').length > {n}")
    time.sleep(0.4)


def pick(pg, bid):
    pg.evaluate(f"select('{bid}', false)")  # select without the auto tour, to keep the shot on the Q&A
    time.sleep(0.3)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()

    # 1 中文问答：每句史实右上角带出处编号，下方列出处与史实核对说明
    pg = b.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=2)
    pg.goto(URL + "/")
    pg.evaluate("localStorage.clear()")
    pg.goto(URL + "/")
    pg.wait_for_selector(".bcard")
    pick(pg, "bagong")
    ask(pg, "这栋楼哪年建成、当初是谁出钱盖的？")
    pg.evaluate("window.scrollTo(0, 0)")
    time.sleep(0.4)
    pg.screenshot(path=OUT / "1_中文问答_每句史实标出处.png")

    # 2 English Q&A incl. a trick question refused by rule
    pg.evaluate("localStorage.clear()")
    pg.goto(URL + "/?lang=en")
    pg.wait_for_selector(".bcard")
    pick(pg, "russochinese")
    ask(pg, "When did Soong Ching Ling live here?")
    ask(pg, "Why did she choose this house?")
    pg.evaluate("window.scrollTo(0, document.querySelectorAll('.q')[0].getBoundingClientRect().top + scrollY - 140)")
    time.sleep(0.4)
    pg.screenshot(path=OUT / "2_英文问答与按规则拒答.png")
    pg.close()

    # 3 手机扫码到点讲解 + 陷阱题“暂无确切资料”
    ctx = b.new_context(viewport={"width": 390, "height": 1500}, device_scale_factor=2, is_mobile=True, has_touch=True)
    m = ctx.new_page()
    m.goto(URL + "/b/zhan?lang=zh")
    m.wait_for_selector(".a")
    time.sleep(1.2)
    if m.is_visible("#ov"):  # headless chromium blocks autoplay speech -> the one-tap overlay appears
        m.click("#ov-go")
    ask(m, "1850年谁住在这里？")
    m.evaluate("window.scrollTo(0, document.querySelector('.hero').offsetTop - 8)")
    time.sleep(0.3)
    m.screenshot(path=OUT / "3_手机扫码到点讲解与陷阱题拒答.png")
    ctx.close()

    # 4 出处清单
    pg = b.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=2)
    pg.goto(URL + "/sources")
    pg.wait_for_selector(".sc")
    time.sleep(0.5)
    pg.screenshot(path=OUT / "4_出处清单_可导出CSV和Markdown.png")

    # 5 二维码讲解牌（打印页）
    pg.goto(URL + "/plates")
    pg.wait_for_selector(".plate img")
    time.sleep(1.0)
    pg.screenshot(path=OUT / "5_二维码讲解牌_A6可打印.png")

    b.close()
print("saved to", OUT)
