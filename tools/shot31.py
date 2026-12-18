"""Take the 5 key screenshots for #31 (needs the app running on 127.0.0.1:8031).

    python run.py 31 &           # then
    python tools/shot31.py [path-to-chrome]
"""
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "31-diagnosis" / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8031"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None
# 一家虚构的同城物流公司，按顾客电话里的说法回答（混合打字和点选）
SAY = [("text", "做同城货运物流的"), ("text", "80 人左右"), ("chips", ["下单录入", "回单/单据处理", "调度派车"]),
       ("text", "司机回单要手工录入对账，调度全靠老师傅经验"), ("text", "TMS 系统导出 Excel，回单是纸质的，用企业微信"),
       ("chips", ["1 人兼职管电脑和网络"]), ("text", "运营经理负责"), ("chips", ["客户个人信息（手机号、地址等）"]),
       ("text", "10万左右"), ("text", "3个月内")]


def say(pg, kind, val):
    if kind == "text":
        pg.fill("#txt", val)
        pg.press("#txt", "Enter")
    else:
        for lab in val:
            pg.locator("#chips .chip", has_text=lab).first.click()
        if pg.locator("#b-ok").count():
            pg.click("#b-ok")
    pg.wait_for_timeout(900)


def clip(pg, top_sel, bottom_sel, path, pad=12, extra=0):
    t = pg.locator(top_sel).first.bounding_box()
    b = pg.locator(bottom_sel).first.bounding_box()
    y0 = t["y"] - pad
    y1 = b["y"] + (b["height"] if extra == 0 else extra)
    pg.screenshot(path=path, full_page=True, clip={"x": 0, "y": y0, "width": 1440, "height": y1 - y0 + pad})


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    pg.goto(URL + "/")
    pg.fill("#company", "汉口某同城物流公司（虚构，80 人）")
    pg.click("#b-start")
    pg.wait_for_timeout(800)
    for kind, val in SAY[:6]:
        say(pg, kind, val)
        time.sleep(1.5)  # a consultant's pace, so the timer shows real elapsed time
    pg.wait_for_timeout(600)
    pg.screenshot(path=OUT / "1_对话问诊进行中_第7问与计时.png")
    for kind, val in SAY[6:]:
        say(pg, kind, val)
    pg.wait_for_selector(".bubble.done", timeout=30000)
    pg.wait_for_timeout(500)
    rid = pg.locator(".bubble.done a").first.get_attribute("href").split("/")[-1]

    pg.goto(f"{URL}/report/{rid}")
    pg.wait_for_timeout(800)
    pg.evaluate("document.querySelector('.toolbar').style.position='static'")
    clip(pg, ".toolbar", "#evidence", OUT / "2_报告现状诊断_五维雷达图与评分依据.png", pad=0)
    clip(pg, "#recs", "#rec2", OUT / "3_报告三个智能体建议_工具数据复核两周MVP.png", extra=330)
    clip(pg, "#gantt", ".formula", OUT / "4_工期甘特图与价格区间计算式.png")

    # 5: report history (3 fictional samples + this one) with downloads, plus the editable rate table
    pg.set_viewport_size({"width": 1440, "height": 620})
    pg.goto(URL + "/#history")
    pg.wait_for_selector("#t-reports tbody tr")
    pg.wait_for_timeout(600)
    pg.locator("#p-history .card").screenshot(path="/tmp/s5a.png")
    pg.click("#tab-settings")
    pg.wait_for_selector("#rate-rows tr")
    pg.wait_for_timeout(600)
    pg.locator("#p-settings .card").screenshot(path="/tmp/s5b.png")
    a, c = Image.open("/tmp/s5a.png"), Image.open("/tmp/s5b.png")
    pad = 40
    out = Image.new("RGB", (max(a.width, c.width) + 2 * pad, a.height + c.height + 3 * pad), (247, 245, 240))
    out.paste(a, (pad, pad))
    out.paste(c, (pad, a.height + 2 * pad))
    out.save(OUT / "5_报告记录_三份样例下载_设置单价表.png")
    b.close()
print("ok", OUT)
