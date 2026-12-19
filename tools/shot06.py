"""Take the 5 key screenshots for #06 (needs the app running on 127.0.0.1:8006)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "06-blade" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
URL = "http://127.0.0.1:8006/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def pick(pg, name, out):
    pg.evaluate("document.getElementById('bm').textContent='识别中…'")
    pg.click(f"#thumbs img[src$='{name}']")
    pg.wait_for_function("!document.getElementById('bm').textContent.includes('识别中')", timeout=120000)
    time.sleep(1.2)
    pg.screenshot(path=OUT / out, full_page=False)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1500, "height": 1100}, device_scale_factor=1, locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script("localStorage.setItem('saig_guide_06','1')")
    pg = ctx.new_page()
    pg.goto(URL)
    pg.wait_for_function("M !== null && document.querySelectorAll('#thumbs img').length > 0", timeout=120000)
    pg.wait_for_function("!document.getElementById('bm').textContent.includes('识别中')", timeout=120000)
    pick(pg, "knife_Knife_scenario_61.jpg", "1_手持刀具红框提示并附置信度和放大图.png")
    pick(pg, "ped_ped_47_img1.jpg", "2_手持雨伞不提示.png")
    pick(pg, "coco_2153.jpg", "3_球棒等长条物不提示并说明最像什么.png")
    pg.click("#runAll")
    pg.wait_for_function("document.getElementById('bstat').textContent.includes('共')", timeout=300000)
    time.sleep(1)
    pg.evaluate("document.getElementById('tbl').scrollIntoView()")
    pg.screenshot(path=OUT / "4_批量测试自动统计召回和误报.png", full_page=True)
    pg.evaluate("window.scrollTo(0,0)")
    pg.fill("#th", "0.4")
    pg.dispatch_event("#th", "input")
    pick(pg, "knife_Knife_scenario_8.jpg", "5_阈值可调与自测结果面板.png")
    b.close()
