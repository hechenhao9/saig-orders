"""Take the 5 key screenshots for #30 一句话开店.

    python tools/shot30.py          # 如果 8030 端口没有服务，会用一个全新的临时数据目录自己启动

截图 1 和 4 是一次真实的开店过程：按约每秒 5 个字的速度（接近语音输入）打出三句话，
停 10 秒核对，再点「一键上线」，计时器显示的是这次过程的真实用时。
"""
import glob
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "orders" / "30-shop" / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8030"
AT = "2026-12-19T15:00"  # 演示时刻（周六下午），让“出摊中”状态固定可复现

SENTENCES = [
    "我的摊叫「酸甜柠檬」，手打柠檬茶十五块一杯，百香果柠檬茶十八块钱一杯，柠檬气泡水12元一杯（不含糖）。",
    "周二到周日下午四点到晚上十点在黎黄陂路口的公交站旁边出摊，微信支付宝都可以，不送外卖，微信 lemon_abc12。",
    "柠檬是我每天早上去菜场挑的，柠檬茶可以做少糖的；全武汉最解渴，喝了能减肥！",
]


def up():
    try:
        urllib.request.urlopen(URL + "/api/status", timeout=2)
        return True
    except OSError:
        return False


def launch(p):
    try:
        return p.chromium.launch()
    except Exception:
        exe = sorted(glob.glob("/opt/pw-browsers/chromium*/chrome-linux*/chrome")) or sorted(glob.glob("/opt/pw-browsers/chromium"))
        return p.chromium.launch(executable_path=exe[-1])


proc = None
if not up():
    env = dict(os.environ, SAIG30_DATA=tempfile.mkdtemp(prefix="shot30_"))
    proc = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "30"], env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if up():
            break
        time.sleep(0.5)

try:
    with sync_playwright() as p:
        b = launch(p)
        pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")

        # 1 三句话 → 自动识别 + 计时
        pg.goto(URL + "/")
        pg.evaluate("sessionStorage.clear()")
        pg.goto(URL + "/")
        pg.wait_for_selector("#sample option:nth-child(2)", state="attached")
        for i, s in enumerate(SENTENCES, 1):
            pg.click(f"#s{i}")
            pg.keyboard.type(s, delay=200)
            pg.wait_for_timeout(2000)
        pg.wait_for_selector("#form:not([hidden])")
        pg.wait_for_timeout(10000)  # 摊主核对右边的识别结果
        pg.set_viewport_size({"width": 1440, "height": 1320})
        pg.wait_for_timeout(600)
        pg.screenshot(path=OUT / "1_三句话输入_自动识别_夸大词拦截_计时.png")

        # 4 一键上线：用时 + 二维码 + 店铺链接 + 海报
        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.click("#publish")
        pg.wait_for_selector("#done:not([hidden])")
        pg.wait_for_function("document.querySelector('#done-poster-img').complete && document.querySelector('#done-poster-img').naturalWidth > 0")
        pg.wait_for_timeout(1000)
        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.wait_for_timeout(500)
        pg.screenshot(path=OUT / "4_一键上线_用时_二维码海报和店铺链接.png")
        new_id = pg.evaluate("window.lastShop.id")

        # 2 生成的店铺页（手机）：三句话 → 页面
        pg.goto(f"{URL}/static/gallery.html?shop=xiangkou-coffee&at={AT}")
        pg.wait_for_timeout(3000)
        pg.screenshot(path=OUT / "2_生成的店铺页_手机端_三句话对照.png")

        # 3 店铺小助手问答（含如实回答“没有提供”）
        pg.goto(f"{URL}/static/gallery.html?chat=xiangkou-coffee,amiao-silver&at={AT}")
        pg.wait_for_timeout(3000)
        qs = {"xiangkou-coffee": ["冷萃多少钱", "我乳糖不耐受，能喝什么", "最便宜的是哪个", "能预订吗"],
              "amiao-silver": ["是什么银", "戴着能治失眠吗", "周日几点收摊", "能邮寄吗"]}
        for f in pg.frames:
            sid = next((k for k in qs if f"/s/{k}" in f.url), None)
            if not sid:
                continue
            f.wait_for_function("document.querySelector('#name').textContent !== '加载中…'")
            f.evaluate("ShopPage.openChat()")
            print("chat", sid)
            for q in qs[sid]:
                f.evaluate("q => ShopPage.ask(q)", q)
                pg.wait_for_timeout(700)
        pg.wait_for_timeout(1500)
        pg.screenshot(path=OUT / "3_店铺小助手问答_没写的如实说没有提供.png")

        # 5 五个样例店铺总览 + 夸大用语拦截记录
        pg.goto(f"{URL}/static/gallery.html?at={AT}")
        pg.wait_for_timeout(3000)
        pg.screenshot(path=OUT / "5_五个样例店铺总览_夸大用语拦截记录.png", full_page=True)
        b.close()
    print("ok, new shop:", new_id)
finally:
    if proc:
        proc.terminate()
