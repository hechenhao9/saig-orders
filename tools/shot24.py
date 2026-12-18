"""Take the 5 key screenshots for #24 (desktop 1440x900 + phone 390x844, device_scale_factor=2).

Starts its own copy of the app on :8024 with a fresh temporary data folder and SAIG_HOST=0.0.0.0 (so the poster QR carries the
LAN address), seeds it through the public API (fictional registrants), then drives Chromium.
Usage:  python tools/shot24.py [chrome-executable]
Writes orders/24-event-planner/screenshots/1_…png … 5_…png
"""
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ORDER = ROOT / "orders" / "24-event-planner"
OUT = ORDER / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8024"
TMP = Path(tempfile.mkdtemp())


def start_server():
    env = dict(os.environ, SAIG24_DATA=str(TMP), SAIG_HOST="0.0.0.0", SAIG24_TICK="5")
    env.pop("SAIG_SMTP_HOST", None)
    proc = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "24"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            urllib.request.urlopen(URL + "/api/info", timeout=1)
            return proc
        except Exception:
            time.sleep(0.5)
    proc.kill()
    sys.exit("app did not start (is port 8024 already in use?)")


def launch(p):
    exe = sys.argv[1] if len(sys.argv) > 1 else None
    if exe:
        return p.chromium.launch(executable_path=exe)
    try:
        return p.chromium.launch()
    except Exception:
        return p.chromium.launch(executable_path=sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"))[-1])


def api(path, body=None, key=None):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"X-Admin-Key": key} if key else {})})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())


SURN = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐"


def register(eid, i, needs=""):
    return api(f"/api/pub/{eid}/register", {"name": f"{SURN[i]}{'女士' if i % 2 else '先生'}", "phone": f"1390000{i:04d}",
                                            "email": f"demo{i}@example.com" if i in (0, 5) else "", "needs": needs, "consent": True})


def main():
    proc = start_server()
    try:
        with sync_playwright() as p:
            b = launch(p)
            ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))

            # ---- 1 输入主题 → 分钟级策划案（预算校验）
            pg.goto(URL + "/#new")
            pg.wait_for_selector("#f-theme")
            pg.fill("#f-theme", "沿黎黄陂路走读近代建筑，用拓印把老街带回家")
            pg.click("#btn-gen")
            pg.wait_for_selector("#btn-pub")
            pg.evaluate("document.querySelector('details').open=false")
            pg.evaluate("window.scrollTo(0, document.querySelector('#draft').offsetTop - 150)")
            time.sleep(0.4)
            pg.screenshot(path=str(OUT / "1_输入主题生成分钟级策划案.png"))
            pg.click("#btn-pub")
            pg.wait_for_selector(".posterwrap img")
            pg.wait_for_function("document.querySelector('.posterwrap img').complete && document.querySelector('.posterwrap img').naturalWidth > 0")
            ev = api("/api/events")[0]
            eid, key = ev["id"], ev["admin_key"]

            # ---- 2 海报（二维码）+ 三端文案 + 极限词检查
            pg.reload()
            pg.wait_for_selector(".tabs button[data-t=promo]")
            pg.click(".tabs button[data-t=promo]")
            pg.wait_for_function("document.querySelector('.posterwrap img') && document.querySelector('.posterwrap img').naturalWidth > 0")
            time.sleep(0.4)
            pg.screenshot(path=str(OUT / "2_带报名二维码的海报和三端文案.png"))

            # ---- 3 手机扫码报名 → 个人页（签到二维码、消息、加入日历、一键取消）
            regs = [register(eid, i, "轮椅 / 行动不便" if i == 3 else "") for i in range(17)]
            ph = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="zh-CN", is_mobile=True, has_touch=True)
            mp = ph.new_page()
            mp.goto(f"{URL}/s/{eid}")
            mp.wait_for_selector("#n")
            mp.fill("#n", "唐女士")
            mp.fill("#p", "13900000099")
            mp.select_option("#nd", "听力不便（需要文字讲稿）")
            mp.check("#ok")
            mp.evaluate("window.scrollTo(0, 250)")
            time.sleep(0.3)
            mp.screenshot(path=str(TMP / "m1.png"))
            mp.click("#f button[type=submit]")
            mp.wait_for_selector(".myqr")
            mp.wait_for_function("document.querySelector('.myqr').naturalWidth > 0")
            time.sleep(0.3)
            mp.screenshot(path=str(TMP / "m2.png"))
            me_url = mp.url.split("?")[0]
            mp.evaluate("window.scrollTo(0, 520)")
            time.sleep(0.2)
            mp.screenshot(path=str(TMP / "m3.png"))
            ims = [Image.open(TMP / f"m{i}.png") for i in (1, 2, 3)]
            gap = 40
            W = sum(i.width for i in ims) + gap * (len(ims) + 1)
            canvas = Image.new("RGB", (W, ims[0].height + 2 * gap), (236, 228, 214))
            x = gap
            for im in ims:
                canvas.paste(im, (x, gap))
                x += im.width + gap
            canvas.save(OUT / "3_手机扫码报名和个人页.png", optimize=True)

            # ---- 4 满员 → 候补 → 一键取消 → 自动递补；提醒发件箱（模拟到点）
            regs += [register(eid, i) for i in range(17, 22)]  # 第 21、22 位进入候补
            api(f"/api/me/{eid}/{regs[4]['token']}/cancel", {})  # 正式名额取消 → 候补第 1 位自动转正
            api(f"/api/ev/{eid}/simulate", {}, key)  # T-1天
            pg.goto(f"{URL}/#ev{eid}")
            pg.wait_for_selector(".tabs")
            pg.click(".tabs button[data-t=regs]")
            pg.wait_for_selector("#btn-sim")
            time.sleep(0.5)
            pg.screenshot(path=str(OUT / "4_满员候补自动递补和提醒发件箱.png"))

            # ---- 5 现场签到 + 活动一页小结
            api(f"/api/ev/{eid}/simulate", {}, key)  # T-2小时
            confirmed = [r for r in api(f"/api/ev/{eid}/regs", key=key) if r["status"] == "confirmed"]
            for r in confirmed[:17]:
                api(f"/api/ev/{eid}/checkin", {"code": r["code"]}, key)
            pg.click(".tabs button[data-t=checkin]")
            pg.wait_for_selector("#code-in")
            pg.fill("#code-in", confirmed[17]["code"])
            pg.press("#code-in", "Enter")
            pg.wait_for_function("document.querySelector('#res').classList.contains('ok')")
            time.sleep(0.5)
            pg.screenshot(path=str(TMP / "c1.png"), clip={"x": 250, "y": 0, "width": 1190, "height": 640})
            api(f"/api/ev/{eid}/simulate", {}, key)  # 反馈邀请
            fb = [(5, ["讲解精彩", "手作好玩"], "拓印很有意思"), (4, ["讲解太短"], "每站能再多讲几分钟"), (5, ["组织有序"], "签到很快"),
                  (5, ["手作好玩"], ""), (4, ["站太久累"], "冬天站着有点冷"), (5, ["讲解精彩", "想多听历史"], "希望办下一期"), (3, ["路线太长"], ""),
                  (5, ["时间合适"], ""), (4, ["手作好玩"], ""), (5, ["组织有序"], "")]
            with_tok = {r["code"]: r["token"] for r in regs}
            for (rating, tags, text), r in zip(fb, confirmed[:18]):
                if r["code"] in with_tok:
                    api(f"/api/me/{eid}/{with_tok[r['code']]}/feedback", {"rating": rating, "tags": tags, "text": text})
            pg.click(".tabs button[data-t=summary]")
            pg.wait_for_function("document.querySelector('.posterwrap img') && document.querySelector('.posterwrap img').naturalWidth > 0")
            time.sleep(0.4)
            pg.screenshot(path=str(TMP / "c2.png"), clip={"x": 250, "y": 0, "width": 1190, "height": 900})
            a, c = Image.open(TMP / "c1.png"), Image.open(TMP / "c2.png")
            canvas = Image.new("RGB", (a.width, a.height + c.height + 24), (228, 217, 200))
            canvas.paste(a, (0, 0))
            canvas.paste(c, (0, a.height + 24))
            canvas.save(OUT / "5_扫码签到和活动一页小结.png", optimize=True)

            # 个人页在提醒到点后的样子（供 README 核对，不作为 5 张主截图）
            mp.goto(me_url)
            mp.wait_for_selector(".msg")
            print("personal page messages:", mp.evaluate("[...document.querySelectorAll('.msg .h span')].map(x=>x.textContent)"))
            if errors:
                print("PAGE ERRORS:", errors)
            b.close()
    finally:
        proc.terminate()
    for f in sorted(OUT.glob("*.png")):
        print(f.name, Image.open(f).size)


if __name__ == "__main__":
    main()
