"""Take the 5 key screenshots for #02 (needs the app running on 127.0.0.1:8002)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "02-traffic" / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8002/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def wait_idle(pg):
    time.sleep(1)
    pg.wait_for_function("!busy", timeout=60000)
    time.sleep(1.5)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1500, "height": 1080}, device_scale_factor=1)
    pg.goto(URL)
    pg.wait_for_function("M !== null && document.querySelectorAll('#thumbs img').length > 0", timeout=60000)
    imgs = "document.querySelectorAll('#thumbs img')"
    # 1 public street photo: three classes counted, checked against the labels
    pg.evaluate(f"{imgs}[4].click()")
    wait_idle(pg)
    pg.screenshot(path=OUT / "1_三类识别并与标注现场核对.png", full_page=True)
    # 2 synthetic still with a forbidden zone + a walk zone drawn, both vehicles flagged
    pg.evaluate(f"{imgs}[{imgs}.length-1].click()")
    wait_idle(pg)
    pg.evaluate("zones.push({id:'zw',type:'walk',name:'步行区（人行道）',pts:[[40,560],[300,560],[300,715],[40,715]]}); redrawShapes(); listZones(); analyze()")
    wait_idle(pg)
    pg.screenshot(path=OUT / "2_禁行区和步行区可画多套并提示.png")
    # 3 save camera zones, reload them
    pg.fill("#camname", "步行街东口")
    pg.click("#b-save")
    time.sleep(1.5)
    pg.evaluate("zones=[]; redrawShapes(); listZones()")
    pg.select_option("#cams", "步行街东口")
    time.sleep(3)
    pg.screenshot(path=OUT / "3_机位区域保存后重新载入.png")
    # 4 sequence: car drives into the zone, confirmed once on the 2nd still, written to the ledger
    pg.click("button[data-seq=zone]")
    pg.wait_for_function("seq && seq.frames && seq.frames.length === 13", timeout=120000)
    pg.evaluate("$('#slider').value=4; showFrame(4)")
    time.sleep(2)
    pg.screenshot(path=OUT / "4_驶入禁行区连续两张确认并写入台账.png", full_page=True)
    # 5 fast bicycle through a crowd: speed measured, alarm once, slow bike ignored
    pg.click("button[data-seq=fast]")
    pg.wait_for_function("seq && seq.frames && seq.frames.length === 16", timeout=120000)
    pg.evaluate("$('#slider').value=3; showFrame(3)")
    time.sleep(2)
    pg.screenshot(path=OUT / "5_非机动车高速穿行人群测速提示.png", full_page=True)
    b.close()
