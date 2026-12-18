"""Take the 5 key screenshots for #22 (needs the app running on 127.0.0.1:8022).

python tools/shot22.py [chrome_path]
Shot 4 uploads a synthetic test photo drawn by this script (no third-party image is used).
"""
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "orders" / "22-pattern-studio" / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8022"
CHROME = sys.argv[1] if len(sys.argv) > 1 else None


def synth_photo(path: Path):
    """A programmatically drawn street-building scene, used as the 'own photo' in shot 4."""
    rng = np.random.default_rng(7)
    h, w = 900, 1200
    img = np.zeros((h, w, 3), np.uint8)
    for y in range(h):
        img[y, :] = (235 - y * 0.08, 205 - y * 0.05, 175 - y * 0.02)
    cv2.rectangle(img, (250, 300), (950, 820), (60, 70, 150), -1)
    cv2.rectangle(img, (230, 280), (970, 310), (40, 40, 60), -1)
    for fl in range(4):
        for b in range(7):
            x, y = 290 + b * 95, 340 + fl * 118
            cv2.rectangle(img, (x, y + 25), (x + 45, y + 90), (230, 225, 215), -1)
            cv2.ellipse(img, (x + 22, y + 25), (22, 22), 0, 180, 360, (230, 225, 215), -1)
            cv2.rectangle(img, (x + 6, y + 28), (x + 39, y + 86), (90, 60, 40), -1)
    cv2.circle(img, (1050, 180), 90, (80, 180, 230), -1)
    cv2.rectangle(img, (0, 820), (w, h), (50, 55, 60), -1)
    img = np.clip(img + rng.normal(0, 8, img.shape), 0, 255).astype(np.uint8)
    cv2.imwrite(str(path), img)


def gen(pg, theme):
    pg.fill("#theme", theme)
    old = pg.evaluate("JOB ? JOB.id : ''")
    pg.click("#go")
    pg.wait_for_function(f"JOB && JOB.id !== '{old}'", timeout=60000)
    pg.wait_for_load_state("networkidle")
    time.sleep(0.8)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
    pg.goto(URL + "/")
    pg.wait_for_selector(".chip")

    # 1 输入主题 → 3 套图案，自动套到明信片 / 帆布袋 / 冰箱贴
    gen(pg, "巴公房子")
    pg.screenshot(path=str(OUT / "1_输入主题出三套图案.png"))

    # 2 印刷稿与印前校验：9 个 PDF 的尺寸、出血、裁切线、字体、DPI 校验 + 整版预览（冰箱贴模切线）
    pg.evaluate("VIEW='print'; SEL=2; render()")
    pg.wait_for_load_state("networkidle")
    time.sleep(0.6)
    pg.screenshot(path=str(OUT / "2_印刷稿与印前校验.png"))

    # 3 素材来源表
    pg.evaluate("VIEW='src'; render()")
    time.sleep(0.4)
    pg.screenshot(path=str(OUT / "3_素材来源表.png"))

    # 4 上传自摄照片 → 3 套描摹图案（合成测试图）
    with tempfile.TemporaryDirectory() as td:
        ph = Path(td) / "流程测试图_程序合成_非真实建筑.jpg"
        synth_photo(ph)
        pg.click("#modes button[data-m=photo]")
        pg.set_input_files("#file", str(ph))
        pg.fill("#author", "墨以文化 设计部")
        pg.fill("#shot", "2026-12-10")
        pg.check("#declare")
        pg.evaluate("VIEW='sets'")
        gen(pg, "照片流程测试")
    pg.evaluate("window.scrollTo(0, 0)")
    time.sleep(0.3)
    pg.screenshot(path=str(OUT / "4_上传自摄照片出图.png"))

    # 5 回到主题任务，放大帆布袋样机 + 整版印刷稿（一键打样包按钮在顶部）
    pg.click("#modes button[data-m=theme]")
    gen(pg, "八七会议会址")
    pg.evaluate("zoom(JOB.sets[1].products[1])")
    pg.wait_for_load_state("networkidle")
    time.sleep(0.8)
    pg.screenshot(path=str(OUT / "5_样机放大与整版稿.png"))
    b.close()
print("saved to", OUT)
