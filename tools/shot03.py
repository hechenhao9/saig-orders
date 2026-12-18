"""Take the 5 key screenshots for #03 (needs the app running on 127.0.0.1:8003)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "03-fall" / "screenshots"
OUT.mkdir(exist_ok=True)
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def idle(pg):
    time.sleep(1)
    pg.wait_for_function("!busy", timeout=60000)
    time.sleep(1.5)


def thumb(pg, name):
    pg.evaluate(f"[...document.querySelectorAll('#thumbs img')].find(i => i.src.includes('{name}')).click()")
    idle(pg)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1500, "height": 1080})
    pg.goto("http://127.0.0.1:8003/")
    pg.wait_for_function("M !== null && document.querySelectorAll('#thumbs img').length > 0", timeout=60000)
    thumb(pg, "sim_laying96")
    pg.screenshot(path=OUT / "1_合成CCTV画面识别倒地并给出依据.png", full_page=True)
    thumb(pg, "coco9891_3")
    pg.screenshot(path=OUT / "2_下蹲难例不误报.png", full_page=True)
    thumb(pg, "dezan_not_fallen014")
    pg.screenshot(path=OUT / "3_坐着不误报.png", full_page=True)
    pg.click("#b-seq")
    pg.wait_for_function("seq && seq.frames && seq.frames.length === 30", timeout=180000)
    time.sleep(2)
    pg.screenshot(path=OUT / "4_倒地满10秒提示并写入台账_头部打码.png", full_page=True)
    pg.evaluate("showFrame(10)")
    time.sleep(2)
    pg.screenshot(path=OUT / "5_旁人下蹲时倒地计时中未提示.png", full_page=True)
    b.close()
