"""Take the 5 key screenshots for #21 (app running: SHOP_DATA=/tmp/shop21s SHOP_PORT=8121 python orders/21-loyalty/backend/app.py --demo).

用法: python tools/shot21.py [端口] [数据目录]   （环境变量 CHROME 可指定浏览器路径）
"""
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "orders" / "21-loyalty" / "screenshots"
OUT.mkdir(exist_ok=True)
PORT = sys.argv[1] if len(sys.argv) > 1 else "8121"
DATA = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/shop21s")
URL = f"http://127.0.0.1:{PORT}"
TMP = Path("/tmp/shot21")
TMP.mkdir(exist_ok=True)

sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(ROOT / "orders" / "21-loyalty"))
from shop import db  # noqa: E402

db.use(DATA / "shop.db")
import o21_core  # noqa: E402

o21_core.register_hooks()


def scan_order(token, items, coupon=None, points=None):
    """Same calls the #17 scan-order page makes when a member checks out."""
    m = db.member_by_token(token)
    sub = sum(p * q for _, p, q in items)
    adj = db.HOOKS["price_adjust"](m, coupon, points, sub)
    oid = db.x("""INSERT INTO orders(no,table_name,mode,status,total,discount,pay,member_id,coupon_id,points_used,paid,source,created_ts)
                  VALUES(?,?,?,?,?,?,?,?,?,?,1,'扫码',?)""", time.strftime("%m%d-") + "088", "A3", "堂食", "已完成", sub,
               adj["discount"], sub - adj["discount"], m["id"], adj["coupon_id"], adj["points_used"], time.time())
    for n, p, q in items:
        db.x("INSERT INTO order_items VALUES(?,?,?,?,?)", oid, 0, n, p, q)
    db.emit("order_created", db.order_full(oid))


def side(paths, out, gap=24, bg=(246, 239, 228)):
    ims = [Image.open(p) for p in paths]
    W = sum(i.width for i in ims) + gap * (len(ims) + 1)
    H = max(i.height for i in ims) + gap * 2
    c = Image.new("RGB", (W, H), bg)
    x = gap
    for i in ims:
        c.paste(i, (x, gap))
        x += i.width + gap
    c.save(out)


def stack(paths, out, gap=16, bg=(250, 246, 239)):
    ims = [Image.open(p) for p in paths]
    W = max(i.width for i in ims)
    H = sum(i.height for i in ims) + gap * (len(ims) - 1)
    c = Image.new("RGB", (W, H), bg)
    y = 0
    for i in ims:
        c.paste(i, (0, y))
        y += i.height + gap
    c.save(out)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ["CHROME"]) if os.environ.get("CHROME") else p.chromium.launch()
    # ---------- phone: one-step join ----------
    ph = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, is_mobile=True, has_touch=True)
    pg = ph.new_page()
    pg.goto(URL + "/m/member")
    pg.wait_for_selector("#join")
    bd = date.today() + timedelta(days=3)
    pg.fill("#nick", "王阿姨")
    pg.select_option("#bm", f"{bd.month:02d}")
    pg.select_option("#bd", f"{bd.day:02d}")
    pg.check('input[data-ch="店内消息"]')
    pg.check('input[data-ch="短信"]')
    pg.fill("#phone", "13800001234")
    pg.screenshot(path=TMP / "1a.png", full_page=True)
    pg.click("#join")
    pg.wait_for_selector(".pts")
    token = pg.evaluate("localStorage.getItem('shop_member')")
    # a scan order (#17) pays with no discount → points accrue automatically
    scan_order(token, [("鱼籽炸酱面", 1800, 2), ("卤蛋", 300, 2), ("酸梅汤", 500, 2)])
    pg.reload()
    pg.wait_for_selector(".pts")
    time.sleep(0.5)
    pg.screenshot(path=TMP / "1b.png")
    side([TMP / "1a.png", TMP / "1b.png"], OUT / "1_扫码一步入会_提醒默认不发_生日券积分自动到账.png")

    # ---------- phone: one-tap unsubscribe ----------
    pg.evaluate("document.querySelector('#unall').scrollIntoView({block:'center'})")
    pg.click('button[data-ch="短信"]')
    time.sleep(0.4)
    pg.evaluate("document.querySelector('#unall').scrollIntoView({block:'center'})")
    time.sleep(0.3)
    pg.screenshot(path=TMP / "2a.png")
    msg = db.q1("SELECT content FROM messages WHERE member_id=(SELECT id FROM members WHERE token=?) AND channel='店内消息' ORDER BY id DESC",
                token)["content"]
    link = msg.split("不想再收：")[1].rstrip("）")
    pg2 = ph.new_page()
    pg2.goto(URL + link)
    time.sleep(0.5)
    pg2.screenshot(path=TMP / "2b.png")
    side([TMP / "2a.png", TMP / "2b.png"], OUT / "2_会员页点一下退订_消息里的链接点一下退订.png")

    # ---------- desktop ----------
    dk = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    d = dk.new_page()
    d.request.post(URL + "/api/auth/login", data={"password": "taoxianju"})
    # coupon: redeem at the counter, then a second try is refused
    code = db.q1("SELECT code FROM coupons WHERE member_id=(SELECT id FROM members WHERE token=?) AND kind='生日券'", token)["code"]
    d.goto(URL + "/admin/members#redeem")
    d.wait_for_selector("#code")
    d.fill("#code", code)
    d.fill("#spend", "32")
    d.click("#look")
    d.wait_for_selector("#do")
    card = d.locator("#p-redeem .card")
    card.screenshot(path=TMP / "3a.png")
    d.click("#do")
    time.sleep(0.6)
    card.screenshot(path=TMP / "3b.png")
    d.click("#look")
    time.sleep(0.6)
    card.screenshot(path=TMP / "3c.png")
    side([TMP / "3a.png", TMP / "3b.png", TMP / "3c.png"], OUT / "3_柜台核销生日券_实收正确_再次核销被拒.png")

    # repurchase overview with drill-down
    d.click('#tabs button[data-p="ov"]')
    d.wait_for_selector("#kpis .kpi")
    time.sleep(0.8)
    d.click('#kpis .kpi[data-k="repeaters"]')
    time.sleep(1)
    d.screenshot(path=OUT / "4_复购率口径公开_趋势_点数字看名单.png")

    # reminders go only to consenting channels; message log shows who was skipped and why
    d.click('#tabs button[data-p="camp"]')
    d.wait_for_selector("#cchans input")
    d.fill("#cdays", "7")
    d.check('#cchans input[value="短信"]')
    d.click("#prev")
    time.sleep(0.6)
    d.click("#send")
    time.sleep(1)
    d.locator("#p-camp .grid2").screenshot(path=TMP / "5a.png")
    d.click('#tabs button[data-p="msg"]')
    time.sleep(1)
    d.evaluate("document.querySelector('#p-msg .scroll').style.maxHeight='430px'")
    d.locator("#p-msg .card").screenshot(path=TMP / "5b.png")
    stack([TMP / "5a.png", TMP / "5b.png"], OUT / "5_到店提醒只发给同意的渠道_未同意记录不发.png")
    b.close()
print("ok", sorted(x.name for x in OUT.iterdir()))
