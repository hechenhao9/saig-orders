"""Take the 5 key screenshots for #18 (app running on SHOP_PORT, default 8118, with an empty SHOP_DATA).

python tools/shot18.py [chrome_path]
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OD = ROOT / "orders" / "18-voice-ledger"
OUT = OD / "screenshots"
OUT.mkdir(exist_ok=True)
U = f"http://127.0.0.1:{os.environ.get('SHOP_PORT', '8118')}"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None

# one recording, three things said in a row (synthetic voice):
# 今天进了二十斤猪肉末，花了三百二。外卖平台进账八百五。鸡蛋两板，一共三十六块。
combo = OD / "samples" / "demo_closing.wav"

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: print("页面错误", e))
    pg.request.post(U + "/api/auth/login", data={"password": "taoxianju"})
    pg.request.post(U + "/api/admin/ledger/demo")
    latest = pg.request.get(U + "/api/admin/ledger/status").json()["latest"]
    pg.goto(U + "/admin/ledger")
    pg.wait_for_selector("#kpis .kpi")
    time.sleep(1)
    # 1 recording → offline recognition → three entries to confirm
    pg.fill("#day", latest)
    pg.set_input_files("#file", str(combo))
    pg.wait_for_selector("#confirm .ent", timeout=60000)
    pg.evaluate("document.activeElement.blur(); window.scrollTo(0, document.querySelector('#voicecard').offsetTop + 150)")
    time.sleep(0.8)
    pg.screenshot(path=OUT / "1_一段录音自动拆成三笔账等店主确认.png")
    pg.click("#save")
    time.sleep(1.5)
    # 2 self test with the 30 bundled recordings
    pg.click("#tabs button[data-t=test]")
    pg.click("#runtest")
    pg.wait_for_selector("#testout table", timeout=120000)
    time.sleep(0.8)
    pg.evaluate("document.querySelector('#panel-test').scrollIntoView()")
    pg.screenshot(path=OUT / "2_30条测试录音逐句识别和拆账自测.png", full_page=True)
    # 3 daily report: scan-order income and spoken income listed separately
    pg.click("#tabs button[data-t=day]")
    time.sleep(1.5)
    pg.screenshot(path=OUT / "3_日报扫码收入和口述收入分开列.png", full_page=True)
    # 4 weekly report with daily bars and Excel export
    pg.click("#tabs button[data-t=week]")
    time.sleep(1.5)
    pg.screenshot(path=OUT / "4_周报按天收支对比上周可导出Excel.png", full_page=True)
    # 5 tomorrow's prep with light rain: every line has its reason
    pg.click("#tabs button[data-t=prep]")
    pg.wait_for_selector("#prep-w")
    pg.select_option("#prep-w", "小雨")
    time.sleep(2)
    pg.wait_for_selector("#prep-w")
    pg.screenshot(path=OUT / "5_明天备料建议每一项都写清理由.png", full_page=True)
    b.close()
print("截图完成：", OUT)
