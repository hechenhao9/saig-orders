"""Take the 5 key screenshots for #09 (app on 127.0.0.1:8009 with the samples imported: POST /api/samples)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "09-search" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("[1-5]_*.png"):  # keep 6_后台接口文档.png (tools/shot_backend.js)
    old.unlink()
URL = "http://127.0.0.1:8009/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def ask(pg, q, out):
    pg.fill("#q", q)
    pg.click("#go")
    pg.wait_for_function("!document.getElementById('grid').textContent.includes('查询中')", timeout=120000)
    time.sleep(2.5)
    pg.screenshot(path=OUT / out, full_page=False)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1500, "height": 1100}, device_scale_factor=1, locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script("localStorage.setItem('saig_guide_09','1')")
    pg = ctx.new_page()
    pg.goto(URL)
    time.sleep(3)
    ask(pg, "下午3点后穿黄色外套、背黑色双肩包的人", "1_一句话拆出时间和衣着条件并排序.png")
    ask(pg, "拉着行李箱的人", "2_结果框出匹配的人并写明依据.png")
    pg.select_option("#cam", index=2)
    ask(pg, "骑自行车的人", "3_摄像头筛选与车辆条件.png")
    pg.select_option("#cam", index=0)
    pg.click(".res .pic")
    time.sleep(2)
    pg.screenshot(path=OUT / "4_原图查看与导入时间来源.png", full_page=False)
    pg.keyboard.press("Escape")
    pg.evaluate("document.getElementById('viewer').hidden = true")
    ask(pg, "穿粉色裙子拿白色手提包的女人", "5_勾选导出ZIP或推送看板复核.png")
    pg.click("#selAll")
    time.sleep(1)
    pg.screenshot(path=OUT / "5_勾选导出ZIP或推送看板复核.png", full_page=False)
    b.close()
