"""Take the 5 key screenshots for #04 (app on 127.0.0.1:8004)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "04-fight" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("[1-5]_*.png"):  # keep 6_后台接口文档.png (tools/shot_backend.js)
    old.unlink()
URL = "http://127.0.0.1:8004/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def idle(pg):
    pg.wait_for_function("!document.getElementById('bm').textContent.includes('中…')", timeout=180000)
    time.sleep(2)


def index_of(pg, name):
    return pg.evaluate(f"M.images.findIndex((x) => x.file.includes({name!r}))")


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1500, "height": 1150}, device_scale_factor=1, locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script("localStorage.setItem('saig_guide_04','1')")
    pg = ctx.new_page()
    pg.goto(URL)
    time.sleep(3)
    pg.click(f"#thumbs img[data-i='{index_of(pg, 'sim/')}']")
    idle(pg)
    pg.screenshot(path=OUT / "1_单张图片提示疑似肢体冲突.png")
    pg.click(f"#thumbs img[data-i='{index_of(pg, '拥抱')}']")
    idle(pg)
    pg.screenshot(path=OUT / "2_拥抱等正常互动不提示.png")
    pg.click("[data-s='0']")
    pg.wait_for_function("document.getElementById('sstat').textContent.includes('完成') || document.querySelectorAll('#strip img').length > 0", timeout=300000)
    time.sleep(3)
    pg.evaluate("document.getElementById('seqs').scrollIntoView()")
    pg.screenshot(path=OUT / "3_连续抓拍确认后提示并留存前后五张.png")
    pg.click("#runAll")
    pg.wait_for_function("document.querySelectorAll('#tbl tr').length > 10", timeout=900000)
    time.sleep(1)
    pg.evaluate("document.getElementById('runAll').scrollIntoView()")
    pg.screenshot(path=OUT / "4_全部示例批量结果.png")
    pg.evaluate("document.getElementById('ev').scrollIntoView({block: 'center'})")
    time.sleep(1)
    pg.screenshot(path=OUT / "5_自测结果与跨域检验.png")
    b.close()
