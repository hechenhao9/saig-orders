"""Take the 5 key screenshots for #32 (needs the app running on 127.0.0.1:8032, ideally with a fresh data/32 DB)."""
import io
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "32-concierge" / "screenshots"
OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
URL = "http://127.0.0.1:8032"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None
FONT = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"


def ask(pg, q):
    n = pg.locator("#msgs .m").count()
    pg.fill("#q", q)
    pg.press("#q", "Enter")
    pg.wait_for_function(f"document.querySelectorAll('#msgs .m').length >= {n + 2}", timeout=15000)
    time.sleep(0.25)


def open_last_sources(pg):
    btns = pg.locator("#msgs .tag.src")
    if btns.count():
        btns.last.click()
        time.sleep(0.2)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()

    # 1 Chinese Q&A
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
    pg = ctx.new_page()
    pg.goto(URL + "/?lang=zh")
    pg.wait_for_selector("#chips button")
    for q in ["几点可以入住？", "早歺几点到几点啊，在几楼吃", "无限网密吗多少", "后天要赶早班飞机，去天河机场咋走比较方便"]:
        ask(pg, q)
    open_last_sources(pg)
    pg.click("#t-nearby")
    time.sleep(0.4)
    pg.screenshot(path=OUT / "1_中文问答_入住早餐WiFi机场.png")
    ctx.close()

    # 2 English Q&A
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="en-GB")
    pg = ctx.new_page()
    pg.goto(URL + "/?lang=en")
    pg.wait_for_selector("#chips button")
    for q in ["hey what time can we check in??", "Could you hang on to our suitcases after we check out?",
              "How do I get to Wuhan station for the bullet train?", "Who were the Panov brothers and why is it called Ba Gong?"]:
        ask(pg, q)
    open_last_sources(pg)
    pg.click("#t-rules")
    time.sleep(0.4)
    pg.screenshot(path=OUT / "2_English问答_自然口语回答.png")
    ctx.close()

    # 3 History with sources expanded
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
    pg = ctx.new_page()
    pg.goto(URL + "/?lang=zh")
    pg.wait_for_selector(".hcard")
    ask(pg, "这栋楼算文物吗，保护级别是啥")
    open_last_sources(pg)
    cards = pg.locator(".hcard .srcbtn")
    for i in (1, 4):
        cards.nth(i).click()
    time.sleep(0.3)
    pg.evaluate("const p=document.querySelector('#p-history'); p.scrollTop = document.querySelectorAll('.hcard')[1].offsetTop - p.offsetTop - 10")
    time.sleep(0.3)
    pg.screenshot(path=OUT / "3_巴公房子历史_逐句出处可展开.png")
    ctx.close()

    # 4 One-tap hand-off: guest phone + desk console, composited side by side
    gctx = b.new_context(viewport={"width": 420, "height": 900}, device_scale_factor=2, locale="zh-CN", is_mobile=True, has_touch=True)
    g = gctx.new_page()
    g.on("console", lambda m: print("console:", m.text))
    g.on("pageerror", lambda e: print("pageerror:", e))
    g.goto(URL + "/?lang=zh")
    g.wait_for_selector("#chips button")
    ask(g, "我护照号E12345678，今晚还有套房吗，多少钱")
    g.click("#deskBtn")
    g.fill("#room", "305")
    g.fill("#note", "想今晚换成套房")
    g.click("#dlgOk")
    time.sleep(0.6)
    dctx = b.new_context(viewport={"width": 1180, "height": 900}, device_scale_factor=2, locale="zh-CN")
    d = dctx.new_page()
    d.goto(URL + "/desk")
    d.wait_for_selector("#pin")
    d.fill("#pin", "2468")
    d.click("#loginForm button")
    d.wait_for_selector(".tk")
    time.sleep(1.2)                       # the ticket waits a moment in the queue: accept time is measured
    d.locator(".tk").first.click()
    d.click("#detail .dhead button.primary")
    time.sleep(0.8)
    d.fill("#rtext", "您好，今晚有一间巴公套房可以升级，差价请到前台确认，我们帮您办理。")
    d.press("#rtext", "Enter")
    time.sleep(1.0)
    d.click("#detail .dhead button:has-text('标记已处理')")
    time.sleep(0.5)
    print("desk ticket:", d.evaluate("JSON.stringify(data.tickets.map(t=>[t.id,t.status]))"))
    time.sleep(2)
    print("guest:", g.evaluate("JSON.stringify([sid, ticket, lastId])"))
    g.wait_for_function("document.querySelectorAll('.rs.on').length === 3", timeout=10000)
    g.locator(".stars button").nth(4).click()
    time.sleep(2.0)
    # a second guest reports smoke: the urgent fast path lands on top of the queue
    o = gctx.new_page()
    o.goto(URL + "/?lang=en")
    o.evaluate("localStorage.removeItem('bg_sid')")
    o.goto(URL + "/?lang=en")
    o.wait_for_selector("#chips button")
    ask(o, "There's smoke in the corridor, I think something is on fire!")
    o.close()
    time.sleep(2.0)
    d.locator(".tk", has_text="房间 305").first.click()
    time.sleep(0.4)
    g.evaluate("document.querySelector('#msgs').scrollTop = 1e6")
    gimg = Image.open(io.BytesIO(g.screenshot()))
    dimg = Image.open(io.BytesIO(d.screenshot()))
    pad, head = 40, 170
    W = gimg.width + dimg.width + pad * 3
    H = max(gimg.height, dimg.height) + head + pad
    canvas = Image.new("RGB", (W, H), "#efe6d6")
    dr = ImageDraw.Draw(canvas)
    f = ImageFont.truetype(FONT, 44)
    fs = ImageFont.truetype(FONT, 32)
    dr.text((pad, 30), "住客手机：一键“联系前台”", fill="#3b2416", font=f)
    dr.text((pad, 92), "已送达 → 前台已接单 → 已处理 → 评分", fill="#7a2f1b", font=fs)
    dr.text((pad * 2 + gimg.width, 30), "前台工作台（PIN 登录，手机可扫码）", fill="#3b2416", font=f)
    dr.text((pad * 2 + gimg.width, 92), "实时队列 · 接单 · 回复即时出现在住客端 · 标记已处理 · 紧急工单置顶", fill="#7a2f1b", font=fs)
    canvas.paste(gimg, (pad, head))
    canvas.paste(dimg, (pad * 2 + gimg.width, head))
    canvas.save(OUT / "4_一键转人工_住客回执与前台工作台.png")
    gctx.close()
    dctx.close()

    # 5 live self-test page
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
    pg = ctx.new_page()
    pg.goto(URL + "/selftest")
    pg.wait_for_function("document.querySelector('#v-zh').textContent.includes('/')", timeout=30000)
    time.sleep(0.5)
    pg.screenshot(path=OUT / "5_20问自测_中英各20问准确率.png", full_page=True)
    ctx.close()
    b.close()
print("ok", sorted(x.name for x in OUT.glob("*.png")))
