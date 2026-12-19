"""Take the 5 key screenshots for #08 (app on 127.0.0.1:8008)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "08-cover" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("[1-5]_*.png"):  # keep 6_后台接口文档.png (tools/shot_backend.js)
    old.unlink()
URL = "http://127.0.0.1:8008/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def idle(pg):
    pg.wait_for_function("!document.getElementById('bm').textContent.includes('中…')", timeout=180000)
    time.sleep(2)


def index_of(pg, name):
    return pg.evaluate(f"M.images.findIndex((x) => x.file.includes({name!r}))")


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1500, "height": 1150}, device_scale_factor=1, locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script("localStorage.setItem('saig_guide_08','1')")
    pg = ctx.new_page()
    pg.goto(URL)
    time.sleep(3)
    if pg.evaluate("!S.enabled"):
        pg.click("#tg")
        time.sleep(1)
    pg.click("#clearc")
    pg.click(f"[data-two='{index_of(pg, '全脸遮挡_1_1')}']")
    idle(pg)
    pg.screenshot(path=OUT / "1_全脸遮挡连续两帧后确认提示.png")
    pg.click("#clearc")
    pg.click(f"[data-two='{index_of(pg, '超大件包裹_0_1')}']")
    idle(pg)
    pg.screenshot(path=OUT / "2_超大件包裹连续两帧后确认提示.png")
    pg.click(f"#thumbs img[data-i='{index_of(pg, '汉服_0_2')}']")
    idle(pg)
    pg.screenshot(path=OUT / "3_汉服等正常装束不提示.png")
    pg.click("#runAll")
    pg.wait_for_function("document.querySelectorAll('#tbl tr').length > 10", timeout=600000)
    time.sleep(1)
    pg.evaluate("document.getElementById('tbl').scrollIntoView()")
    pg.screenshot(path=OUT / "4_全部示例批量结果与自测统计.png")
    pg.evaluate("document.getElementById('swbox').scrollIntoView({block: 'center'})")
    time.sleep(1)
    pg.screenshot(path=OUT / "5_一键开关与值守时段设置.png")
    b.close()
