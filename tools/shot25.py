"""Take the 5 key screenshots for #25. Starts its own temporary instance on port 8025.
python tools/shot25.py [chromium-executable]"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, PngImagePlugin
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ORDER = ROOT / "orders" / "25-aigc-check"
OUT = ORDER / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8025/"
TMP = Path(tempfile.mkdtemp())

# fresh runtime data so the screenshots are reproducible
saves = ORDER / "saves"
if saves.exists():
    shutil.rmtree(saves)
proc = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "25"], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(80):
    try:
        urllib.request.urlopen(URL + "health", timeout=1)
        break
    except Exception:
        time.sleep(0.5)

sys.path[:0] = [str(ROOT), str(ORDER)]
from common.moyi import aigc  # noqa: E402

import json  # noqa: E402

man = json.loads((ORDER / "testset" / "own40" / "manifest.json").read_text("utf-8"))
clean = [m for m in man if not m["text"] and not m["implicit"]]
base = Image.open(ORDER / "testset" / "own40" / clean[0]["file"]).convert("RGB")
p_plain = TMP / "海报草图_未加标识.jpg"
base.save(p_plain, quality=92)
# a picture someone else generated with Stable Diffusion: carries its generation parameters
info = PngImagePlugin.PngInfo()
info.add_text("parameters", "old street, red brick, Steps: 30, Sampler: Euler a, Model: sd_xl_base_1.0")
p_sd = TMP / "他人作品_带生成参数.png"
Image.open(ORDER / "testset" / "own40" / clean[1]["file"]).convert("RGB").save(p_sd, pnginfo=info)

try:
    with sync_playwright() as p:
        exe = sys.argv[1] if len(sys.argv) > 1 else None
        b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
        pg.goto(URL)
        # 1 一键检查 40 张自带测试图
        pg.click("#b-test")
        pg.wait_for_function("document.querySelector('#prog').textContent.startsWith('完成')", timeout=240000)
        time.sleep(0.5)
        pg.screenshot(path=str(OUT / "1_批量自查40张_显式隐式一表看清.png"))
        # 2 scroll to rows that show non-compliant / implicit-only details
        idx = pg.evaluate("""RESULTS.findIndex(r => r.explicit.verdict==='有' && !r.compliance.ok)""")
        pg.evaluate(f"document.querySelectorAll('#rows tr')[{max(0, idx - 1)}].scrollIntoView()")
        pg.evaluate("window.scrollBy(0,-90)")
        time.sleep(0.4)
        pg.screenshot(path=str(OUT / "2_逐条对照国标_字太小与只有隐式标识.png"))
        # 3 加标识并读回
        pg.evaluate("window.scrollTo(0,0)")
        pg.set_input_files("#files", str(p_plain))
        pg.wait_for_function("RESULTS[0] && RESULTS[0].name.includes('海报草图')", timeout=60000)
        pg.click("#rows tr:first-child button[data-a=mark]")
        pg.fill("#mtool", "通义万相")
        pg.click("#b-mark")
        pg.wait_for_selector("#mres pre", timeout=60000)
        time.sleep(1.0)
        pg.screenshot(path=str(OUT / "3_写入显式和隐式标识_立即读回一致.png"))
        # 4 拒绝：他人作品带生成参数
        pg.click("nav button[data-v=check]")
        pg.set_input_files("#files", str(p_sd))
        pg.wait_for_function("RESULTS[0] && RESULTS[0].name.includes('他人作品')", timeout=60000)
        pg.click("#rows tr:first-child button[data-a=mark]")
        pg.click("#b-mark")
        pg.wait_for_selector("#mres .note.red", timeout=60000)
        time.sleep(0.6)
        pg.screenshot(path=str(OUT / "4_红线_不去除不覆盖他人标识.png"))
        # 5 登记表
        pg.click("nav button[data-v=check]")
        works = [("已加标识", "已获授权", "通义万相", "提示词：江岸老街红砖拱窗，暖色；底图为本人拍摄", "自有 + 平台用户协议", "墨以文化 设计部")]
        for i, (key, st, tool, detail, lic, author) in enumerate(works):
            pg.evaluate(f"(() => {{ const k = RESULTS.findIndex(r => r.name.includes('{key}')); document.querySelectorAll('#rows tr')[k].querySelector('button[data-a=reg]').click(); }})()")
            time.sleep(0.8)
            pg.fill("#r-title", "巴公房子主题海报草图")
            pg.fill("#r-ai_tool", tool)
            pg.fill("#r-source_detail", detail)
            pg.fill("#r-license", lic)
            pg.fill("#r-author", author)
            pg.click("#b-reg")
            time.sleep(0.6)
        for key in ("测试集_07", "测试集_15", "测试集_22"):
            pg.click("nav button[data-v=check]")
            pg.evaluate(f"(() => {{ const k = RESULTS.findIndex(r => r.name.includes('{key}')); if (k >= 0) document.querySelectorAll('#rows tr')[k].querySelector('button[data-a=reg]').click(); }})()")
            time.sleep(0.8)
            pg.fill("#r-license", "测试用（COCO 底图 CC BY 4.0）")
            pg.fill("#r-author", "SAIG 测试集")
            pg.click("#b-reg")
            time.sleep(0.6)
        pg.click("#b-regnew")
        pg.click("#rrows tr:last-child")
        time.sleep(3.2)
        pg.screenshot(path=str(OUT / "5_作品登记表_自动判断能否发布_可导出Excel.png"))
        b.close()
finally:
    proc.terminate()
print("saved to", OUT)
