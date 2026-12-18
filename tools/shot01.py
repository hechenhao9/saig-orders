"""Take the 5 key screenshots for #01 (needs the app running on 127.0.0.1:8001)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "01-crowd" / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8001/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1500, "height": 1000}, device_scale_factor=1)
    pg.goto(URL)
    pg.evaluate("localStorage.clear()")
    pg.goto(URL)
    pg.wait_for_function("document.querySelector('#k-ms').textContent !== '–'", timeout=60000)

    def idx(name):
        return pg.evaluate(f"[...document.querySelectorAll('.thumbs img')].findIndex(i => i.src.includes('{name}'))")

    def click_img(name, mode=None):
        if mode:
            pg.click(f"#modes button[data-m={mode}]")
            time.sleep(1.5)
        pg.evaluate(f"document.querySelectorAll('.thumbs img')[{idx(name)}].click()")
        time.sleep(3)

    # 1 dense crowd, scene profile "高密度", whole-frame heat map, truth check
    click_img("A_IMG_11", mode="dense")
    pg.fill("#truth", "1068")
    pg.dispatch_event("#truth", "input")
    time.sleep(1)
    pg.screenshot(path=OUT / "1_高密度自动计数和热力图.png")
    # 2 street scene with a drawn monitoring zone and truth check
    pg.click("#modes button[data-m=auto]")
    time.sleep(1)
    click_img("B_IMG_18")
    pg.evaluate("st.set('zone','poly',[[300,330],[1020,300],[1020,760],[200,760]],'#22c55e','监测区域'); $('#area').value=160; cfgChanged()")
    time.sleep(3)
    pg.fill("#truth", "235")
    pg.dispatch_event("#truth", "input")
    time.sleep(1)
    pg.screenshot(path=OUT / "2_划区域计数和现场核对误差.png")
    # 3 thresholds by head count over the whole frame -> level changes
    pg.evaluate("st.set('zone'); cfgChanged()")
    time.sleep(2)
    pg.click("#metric button[data-v=count]")
    for k, v in (("#c1", "40"), ("#c2", "80"), ("#c3", "150")):
        pg.fill(k, v)
        pg.dispatch_event(k, "change")
    time.sleep(3)
    pg.screenshot(path=OUT / "3_阈值改成按人数后等级随之变化.png")
    # 4 sequence: in/out counting, 10-minute trend with 95% interval and ETA
    pg.click("#metric button[data-v=density]")
    pg.click("#modes button[data-m=auto]")
    time.sleep(1)
    pg.click("#b-seq")
    pg.wait_for_function("document.querySelector('#s-in').textContent !== '–'", timeout=120000)
    time.sleep(1)
    pg.evaluate("document.querySelector('#chart').scrollIntoView({block:'center'})")
    pg.screenshot(path=OUT / "4_进出人数和10分钟趋势预测.png")
    # 5 live source from a video file + review ledger
    video = sys.argv[2] if len(sys.argv) > 2 else ""
    if video:
        pg.fill("#src-url", video)
        pg.fill("#src-int", "0.5")
        pg.click("#b-src")
        time.sleep(25)
        pg.evaluate("document.querySelector('#alerts').scrollIntoView({block:'center'})")
        pg.screenshot(path=OUT / "5_接入视频流和提示复核台账.png", full_page=False)
    b.close()
print("ok")
