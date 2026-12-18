"""Take the 5 key screenshots for #05 (needs the app running on 127.0.0.1:8005)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "05-gathering" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
URL = "http://127.0.0.1:8005/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def run_seq(pg, name, n):
    pg.evaluate("seq = null")
    pg.click(f"button[data-seq={name}]")
    pg.wait_for_function(f"seq && seq.frames && seq.frames.length === {n}", timeout=180000)
    time.sleep(2.5)


def goto_frame(pg, i):
    pg.evaluate(f"$('#slider').value={i}; showFrame({i})")
    time.sleep(1.5)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1500, "height": 1250}, device_scale_factor=1, locale="zh-CN")
    pg.goto(URL)
    pg.wait_for_function("M !== null && document.querySelectorAll('#thumbs img').length > 0", timeout=60000)
    # 1 gathering: ring forms and stays 90 s -> one alert with snapshot + count curve in the ledger
    run_seq(pg, "gather", 24)
    pg.screenshot(path=OUT / "1_围聚停留超时提示并附截图和人数曲线.png", full_page=True)
    # 2 surge: 18 people pour in within 20 s -> one alert, baseline and slope shown
    run_seq(pg, "surge", 24)
    pg.screenshot(path=OUT / "2_人数突增对比基线和上升速度后提示.png", full_page=True)
    # 3 pass-through groups and a 40 s stop: candidate clusters, never an alert
    run_seq(pg, "pass", 20)
    goto_frame(pg, 12)
    pg.screenshot(path=OUT / "3_路过人群和短暂停留不提示.png", full_page=True)
    # 4 whitelist zone: 8 people waiting at the bus stop are not counted; camera settings saved + reloaded
    run_seq(pg, "zone", 24)
    pg.fill("#camname", "步行街东口")
    pg.click("#b-save")
    time.sleep(1.2)
    pg.evaluate("zones=[]; periods=[]; redrawShapes(); listZones(); listPeriods()")
    pg.select_option("#cams", "步行街东口")
    time.sleep(2)
    pg.fill("#when", "2026-12-18T16:40")
    pg.click("#b-check")
    time.sleep(1)
    goto_frame(pg, 20)
    pg.screenshot(path=OUT / "4_白名单区候车不计入且机位设置保存后载入.png", full_page=True)
    # 5 the same gathering inside the 放学接送 period: recognised, suppressed
    run_seq(pg, "time", 24)
    pg.fill("#when", "2026-12-19T16:40")
    pg.click("#b-check")
    time.sleep(1)
    pg.screenshot(path=OUT / "5_白名单时段内识别到围聚但不提示.png", full_page=True)
    b.close()
