"""Take the 5 key screenshots for #10 (needs `python run.py 10` on 127.0.0.1:8010 and make_demo.py data)."""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "10-board" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
URL = "http://127.0.0.1:8010"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1680, "height": 1000}, device_scale_factor=1, locale="zh-CN",
                        timezone_id="Asia/Shanghai")
    ctx.add_init_script("localStorage.setItem('saig_guide_10','1')")  # skip the first-open guide
    pg = ctx.new_page()
    pg.goto(URL + "/")
    pg.wait_for_selector(".it")
    pg.wait_for_selector(".audit li")
    # 1 map point -> list filter -> detail snapshot (three-way linkage)
    pg.click("#map .cam:has-text('步行街中段')") if pg.locator("#map .cam:has-text('步行街中段')").count() else None
    time.sleep(1.2)
    pg.locator(".it").first.click()
    time.sleep(1.5)
    pg.screenshot(path=OUT / "1_地图点位_列表_截图三者联动.png")
    # 2 review: pending one -> 确认 then 已处置 with a record; audit chain grows
    pg.click("#fCam")
    pg.select_option("#fStatus", "待复核")
    time.sleep(1.2)
    pg.locator(".it").first.click()
    time.sleep(1)
    pg.fill("#actor", "张警官")
    pg.fill("#note", "调看前后画面，情况属实，已通知巡逻组")
    pg.click(".act[data-to='确认']")
    time.sleep(1.2)
    pg.select_option("#fStatus", "确认")
    time.sleep(1.2)
    pg.locator(".it").first.click()
    time.sleep(1)
    pg.fill("#note", "巡逻组 6 分钟到场疏导，现场恢复正常")
    pg.click(".act[data-to='已处置']")
    time.sleep(1.5)
    pg.select_option("#fStatus", "已处置")
    time.sleep(1.2)
    pg.locator(".it").first.click()
    time.sleep(1.5)
    pg.screenshot(path=OUT / "2_确认误报已处置三按钮与不可删改处置记录.png")
    # 3 phone page (390 px) paired by QR code
    link = pg.evaluate("B.api('/api/link')")
    m = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="zh-CN",
                      timezone_id="Asia/Shanghai", is_mobile=True, has_touch=True)
    mp = m.new_page()
    mp.goto(URL + "/m?k=" + link["code"])
    mp.wait_for_selector(".it")
    mp.locator(".it").first.click()
    mp.wait_for_selector("#sheet .act")
    time.sleep(1.2)
    pg.select_option("#fStatus", "")
    pg.click("#bPhone")
    time.sleep(1)
    pg.screenshot(path=OUT / "_qr.png")
    mp.screenshot(path=OUT / "_m.png")
    # stitch desktop QR + phone side by side
    from PIL import Image
    q = Image.open(OUT / "_qr.png")
    ph = Image.open(OUT / "_m.png").resize((390 * 2 * 1000 // 1688, 1000))
    canvas = Image.new("RGB", (q.width + ph.width + 30, q.height), (233, 237, 242))
    canvas.paste(q, (0, 0))
    canvas.paste(ph, (q.width + 30, 0))
    canvas.save(OUT / "3_手机扫码联动复核_电脑实时同步.png")
    (OUT / "_qr.png").unlink()
    (OUT / "_m.png").unlink()
    pg.click(".mbox button")
    # 4 big screen without images
    s = b.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1, locale="zh-CN",
                      timezone_id="Asia/Shanghai")
    sp = s.new_page()
    sp.goto(URL + "/screen")
    sp.wait_for_selector("#feed div")
    time.sleep(2)
    sp.screenshot(path=OUT / "4_大屏态势_无截图模式.png")
    # 5 daily report
    rp = ctx.new_page()
    rp.set_viewport_size({"width": 1100, "height": 1600})
    rp.goto(URL + "/report")
    rp.wait_for_selector(".kp")
    time.sleep(1)
    rp.screenshot(path=OUT / "5_值班日报自动生成_可打印导出.png", full_page=True)
    b.close()
print("ok", sorted(x.name for x in OUT.glob("*.png")))
