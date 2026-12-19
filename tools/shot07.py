"""Take the 5 key screenshots for #07 (app on 127.0.0.1:8007; loads the 4-camera sample gallery if empty)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "07-trace" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("[1-5]_*.png"):  # keep 6_后台接口文档.png (tools/shot_backend.js)
    old.unlink()
URL = "http://127.0.0.1:8007/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1500, "height": 1150}, device_scale_factor=1, locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script("localStorage.setItem('saig_guide_07','1')")
    pg = ctx.new_page()
    pg.goto(URL)
    time.sleep(3)
    pg.click("#tabs button:nth-child(1)")
    time.sleep(2)
    pg.click("#strip img:nth-child(3)")
    time.sleep(2)
    pg.screenshot(path=OUT / "1_按机位浏览抓拍并点选目标.png")
    pg.click(".view .t")
    pg.wait_for_function("R && R.trajectory", timeout=120000)
    time.sleep(2.5)
    pg.screenshot(path=OUT / "2_四个机位找回同一人并按时间画轨迹.png", full_page=True)
    pg.evaluate("document.getElementById('cols').scrollIntoView()")
    time.sleep(1)
    pg.screenshot(path=OUT / "3_各机位候选可人工确认或排除.png")
    # object mode: a suitcase / bike if the gallery has one
    has_obj = pg.evaluate("""async () => { const imgs = await (await fetch('/api/images')).json();
      for (const i of imgs) { const d = await (await fetch('/api/image/' + i.id)).json();
        const t = d.targets.find((x) => ['手提包','双肩包','行李箱'].includes(x.kind) && (x.box[2]-x.box[0])*(x.box[3]-x.box[1]) > 0.04*d.w*d.h); if (t) return [d.camera, i.id, t.kind]; } return null; }""")
    if has_obj:
        pg.evaluate(f"cam = {has_obj[0]!r}; stats(); strip().then(() => show({has_obj[1]}))")
        time.sleep(2)
        pg.fill("#th", "0.8")  # objects look more alike than people: a stricter threshold keeps the track clean
        pg.evaluate(f"[...document.querySelectorAll('.view .t')].find((e) => e.textContent.includes({has_obj[2]!r})).click()")
        time.sleep(4)
    pg.evaluate("window.scrollTo(0,0)")
    pg.screenshot(path=OUT / "4_物品溯源（行李箱电动车等）.png", full_page=True)
    pg.goto(URL + "?" )
    time.sleep(2)
    pg.set_viewport_size({"width": 420, "height": 900})
    time.sleep(1)
    pg.screenshot(path=OUT / "5_手机端查看.png", full_page=False)
    b.close()
