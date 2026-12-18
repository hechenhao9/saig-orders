"""Take the 5 key screenshots for #33 (needs the app running on 127.0.0.1:8033: `python run.py 33`).

Plays one fictional conversation (老周, samples/conversations.json) through the real UI, seals it with a passphrase,
then opens the NFC card page on a phone-sized viewport. Optional argv[1]: path to a Chromium executable.
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ORDER = Path(__file__).resolve().parents[1] / "orders" / "33-capsule"
OUT = ORDER / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8033/"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None
CONV = {c["id"]: c for c in json.loads((ORDER / "samples" / "conversations.json").read_text("utf-8"))}["hankou"]
PASS = "zhou-2026-reganmian"


def stats():
    return json.loads(urllib.request.urlopen(URL + "api/stats").read())


def launch(p):
    if CHROME:
        return p.chromium.launch(executable_path=CHROME)
    try:
        return p.chromium.launch()
    except Exception:  # browser build mismatch in some containers
        for c in sorted(Path("/opt/pw-browsers").glob("chromium-*/chrome-linux*/chrome")):
            return p.chromium.launch(executable_path=str(c))
        raise


with sync_playwright() as p:
    b = launch(p)
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    pg.goto(URL)
    pg.wait_for_selector(".msg.bot")
    before = stats()["capsules"]
    keys = ["now", "proud", "ask", "keep", "thanks"]

    def answer(k):
        pg.fill("#ans", CONV["answers"][k])
        pg.click("#send")
        time.sleep(0.5)

    # simulate a user who started 64 s ago (typing/voice speed), answer 3 of 5
    for k in keys[:3]:
        answer(k)
    pg.evaluate("S.started = Date.now() - 64000")
    pg.fill("#ans", "那口芝麻")  # typing in progress
    time.sleep(0.8)
    pg.screenshot(path=OUT / "1_聊天进行中_3分钟倒计时.png")

    pg.fill("#ans", "")
    for k in keys[3:]:
        answer(k)
    pg.wait_for_selector("#p2:not(.hide)")
    pg.evaluate("S.started = Date.now() - 98000")
    pg.click(".pair[data-sec=now]")
    time.sleep(0.8)
    pg.screenshot(path=OUT / "2_成文_原话对照高亮_原话保留率.png")

    pg.click("#b-to3")
    pg.wait_for_selector("#p3:not(.hide)")
    pg.click("#se button[data-v=autumn]")  # the owner picks another palette
    pg.click("#mo button[data-v=dusk]")
    pg.evaluate("S.started = Date.now() - 121000")
    pg.click("#b-to4")
    pg.wait_for_selector("dialog[open]")
    pg.fill("#pw1", PASS)
    pg.fill("#pw2", PASS)
    time.sleep(0.6)
    assert stats()["capsules"] == before, "nothing may be stored before the owner confirms"
    pg.screenshot(path=OUT / "3_配图_本人确认弹层_未确认不保存.png")

    pg.check("#agree")
    pg.click("#b-seal")
    pg.wait_for_selector("#p5:not(.hide)", timeout=60000)
    time.sleep(1)
    assert stats()["capsules"] == before + 1
    cap = pg.evaluate("S.capsule")
    pg.screenshot(path=ORDER / "saves" / "done_preview.png", full_page=True)  # step 5 page, for checking only (saves/ is gitignored)

    phone = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    phone.goto(f"{URL}c/{cap['id']}")
    phone.wait_for_selector("#qr img")
    time.sleep(1)
    phone.screenshot(path=OUT / "4_NFC卡片页_写入NFC_二维码_开启倒计时.png", full_page=True)

    phone.fill("#pw", PASS)
    phone.click("#b-unlock")
    phone.wait_for_selector("#opened:not(.hide)", timeout=60000)
    time.sleep(1.2)
    phone.evaluate("document.querySelector('#cardsec').classList.add('hide')")
    phone.screenshot(path=OUT / "5_加密封存后本人口令解锁_公开开关默认关闭.png", full_page=True)
    b.close()
    print("ok", cap)
