"""Builds every #20 deliverable from the shop's live data:
2 张 A2 门店海报 + 1 张 A3 菜单（印刷 PDF 带出血/裁切线、300dpi JPG、可编辑 SVG 源文件）
6 张小红书图 1242×1656 + 小红书 / 大众点评文案，标识自检报告，整包 ZIP。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import sys
import time
import zipfile
from datetime import date
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from shop import db  # noqa: E402

import o20_aigc as aigc  # noqa: E402
import o20_copy as copymod  # noqa: E402
from o20_layout import AI_BADGE, Doc  # noqa: E402

ASSETS = HERE / "assets" / "ai"
DPI = 300
MM = DPI / 25.4
BLEED = 3.0
SAFE = 6.0       # text keeps ≥6 mm inside the trim line (bleed 3 mm + cutting tolerance)
SLUG = 12.0      # margin outside the bleed that carries crop marks

INK, CREAM, PAPER = "#231811", "#f3e6cf", "#fbf5ea"
RED, GOLD, MUTE, BROWN = "#b23a2a", "#d49a3a", "#7d6a58", "#3b2a1f"

SLOTS = {  # slot -> (label shown to the owner, what to photograph)
    "hero": ("招牌面主图", "鱼籽炸酱面俯拍或 45° 角，碗占画面大半"),
    "bowl2": ("招牌面第二张", "同一碗面的另一个角度，背景干净"),
    "mix": ("拌面过程", "筷子挑起拌好的面"),
    "sides": ("小菜饮品", "黄瓜、卤蛋、豆干、酸梅汤摆在一起"),
    "storefront": ("门头", "白天或傍晚的门头，横拍"),
    "interior": ("店内环境", "桌椅和后厨，不拍到顾客的脸"),
}
MIN_TEXT = {  # role -> minimum character height (mm for print, px for social)
    "poster": {"title": 25.0, "body": 5.0, "small": 3.5, "ai_badge": 5.0, "ai_note": 3.5},
    "menu": {"title": 10.0, "body": 3.5, "small": 2.8, "ai_badge": 3.5, "ai_note": 2.8},
    "social": {"title": 60, "body": 30, "small": 24, "ai_badge": 24, "ai_note": 22},
}


def data_dir() -> Path:
    d = db.DATA / "posters"
    (d / "uploads").mkdir(parents=True, exist_ok=True)
    (d / "out").mkdir(parents=True, exist_ok=True)
    return d


def slot_image(slot: str) -> tuple[Path, bool]:
    """Owner's own photo wins; otherwise the AI illustration (ai=True → must carry labels)."""
    up = data_dir() / "uploads"
    for ext in (".jpg", ".png", ".jpeg", ".webp"):
        p = up / f"{slot}{ext}"
        if p.exists():
            return p, False
    gen = data_dir() / "ai" / f"{slot}.jpg"  # 店里现场用大模型重画的示意图（同样带 AI 标识）
    if gen.exists():
        return gen, True
    return ASSETS / f"{slot}.jpg", True


def item_price(menu, name):
    for m in menu:
        if m["name"] == name:
            return m["price"]
    return 0


def y(c):
    return f"{c / 100:.2f}".rstrip("0").rstrip(".")


def order_url() -> str:
    from shop.app import public_base
    return public_base() + "/m/"


# ---------------------------------------------------------------- print: A2 poster 1 (signature bowl)
def poster_signature(shop, menu) -> Doc:
    W, H = 420 + 2 * BLEED, 594 + 2 * BLEED
    d = Doc(W, H, MM, BLEED, bg=INK, name="海报1_招牌鱼籽炸酱面_A2", kind="print", safe=BLEED + SAFE + 2)
    L = BLEED + 24  # left text column
    img, ai = slot_image("hero")
    d.image(img, 0, 0, W, 400, ai=ai, shade=1.0, shade_top=0.55, badge_size=7, label_pos="tr")
    d.text(L, BLEED + 24, shop["name"], "brush", 22, CREAM, role="body")
    d.line(L, BLEED + 52, L + 60, BLEED + 52, GOLD, 0.8)
    d.text(L, BLEED + 57, "江岸老街 · 现拌现吃", "serif", 9, CREAM, weight=500, role="body", spacing=0.2)
    # title over the darkened bottom of the photo
    d.text(L - 2, 318, "鱼籽炸酱面", "brush", 74, CREAM, role="title")
    d.text(L, 404, "手工碱水面 · 现炒肉末炸酱 · 橙色鱼籽", "serif", 15, GOLD, weight=600, role="body", spacing=0.08)
    # price seal
    cx, cy, r = W - BLEED - 74, 262, 46
    d.circle(cx, cy, r, RED)
    d.circle(cx, cy, r - 4, None, CREAM, 0.8)
    d.ctext(cx, cy - 24, "招牌价", "sans", 9, CREAM, weight=500)
    d.ctext(cx, cy + 2, y(item_price(menu, "鱼籽炸酱面")), "serif", 34, "#ffffff", weight=800, role="title")
    d.ctext(cx, cy + 27, "元 / 碗", "sans", 9, CREAM, weight=500)
    # three points
    pts = [("面", "手工碱水面", "每天现做，煮好过一道凉水，筋道不坨"),
           ("酱", "现炒肉末炸酱", "黄酱甜面酱小火慢炒，咸香不辣"),
           ("籽", "鲜鱼籽", "拌开后每一口都有颗粒感")]
    cw = (W - 2 * L - 2 * 14) / 3
    for i, (k, t, s) in enumerate(pts):
        x0 = L + i * (cw + 14)
        d.rect(x0, 440, cw, 96, "#2f2118", r=4, stroke="#4a3526", sw=0.6)
        d.circle(x0 + 22, 462, 14, GOLD)
        d.ctext(x0 + 22, 462, k, "brush", 19, INK)
        d.text(x0 + 44, 452, t, "serif", 12, CREAM, weight=700, role="body")
        d.text(x0 + 12, 484, s, "sans", 8, "#d8c7b0", weight=400, max_w=cw - 24, lh=1.5, role="body")
    # footer: address, hours, QR
    fy = 552
    d.line(L, fy - 6, W - L, fy - 6, "#4a3526", 0.6)
    q = 38
    d.qr(order_url(), W - L - q, fy, q, fg=INK, bg=CREAM)
    d.text(W - L - q - 8, fy + 4, "扫码看菜单", "sans", 8, CREAM, weight=500, anchor="r", role="body")
    d.text(W - L - q - 8, fy + 16, "到店点单", "sans", 8, CREAM, weight=500, anchor="r", role="body")
    d.text(L, fy, f"营业时间　{shop['hours']}", "sans", 8, CREAM, weight=500, role="body")
    d.text(L, fy + 12, shop["address"], "sans", 7, "#bfae98", weight=400, max_w=250, role="small")
    if ai:
        d.text(L, H - BLEED - SAFE - 6, "图中菜品为AI生成示意图，以店内实物为准", "sans", 4.5, "#bfae98", role="ai_note")
    return d


# ---------------------------------------------------------------- print: A2 poster 2 (scan to order + members)
def poster_order(shop, menu) -> Doc:
    W, H = 420 + 2 * BLEED, 594 + 2 * BLEED
    d = Doc(W, H, MM, BLEED, bg=PAPER, name="海报2_扫码点单和会员_A2", kind="print", safe=BLEED + SAFE + 2)
    L = BLEED + 26
    R = W - L
    d.rect(0, 0, W, 214, RED)
    d.text(L, 34, shop["name"], "brush", 18, CREAM, role="body")
    d.text(L, 62, "坐下扫一扫", "brush", 64, "#ffffff", role="title")
    d.text(L, 140, "点面不用排队，堂食打包都可以", "serif", 17, CREAM, weight=600, role="body")
    # QR card overlapping the band
    cw = 152
    cx0 = R - cw
    qs = 116
    d.rect(cx0, 168, cw, 176, "#ffffff", r=6, stroke="#e6d6bd", sw=0.8)
    d.qr(order_url(), cx0 + (cw - qs) / 2, 180, qs, fg=INK, bg="#ffffff")
    d.text(cx0 + cw / 2, 304, "微信 / 相机扫码", "sans", 11, INK, weight=700, anchor="m", role="body")
    d.text(cx0 + cw / 2, 322, "看菜单 · 点单", "sans", 8, MUTE, anchor="m", role="body")
    # steps (left column)
    steps = [("1", "扫桌上的二维码", "桌号自动带上，打包选「打包」"),
             ("2", "选面、加料、下单", "价格和售罄实时更新，下单前核对金额"),
             ("3", "后厨马上收到", "做好后按桌号送到，打包在窗口取")]
    sy = 246
    d.text(L, sy, "三步点单", "serif", 20, INK, weight=800, role="body")
    for i, (n, t, sub) in enumerate(steps):
        yy = sy + 36 + i * 50
        d.circle(L + 16, yy + 14, 16, GOLD)
        d.ctext(L + 16, yy + 14, n, "serif", 19, "#ffffff", weight=800)
        d.text(L + 42, yy, t, "serif", 15, INK, weight=700, role="body")
        d.text(L + 42, yy + 21, sub, "sans", 9, MUTE, role="body")
    # photo (left, bottom)
    img, ai = slot_image("sides")
    d.image(img, L, 436, cx0 - 14 - L, 104, ai=ai, r=6, badge_size=6, focus=(0.5, 0.45))
    # members (right column, under the QR card)
    my = 356
    d.rect(cx0, my, cw, 184, "#f3e6cf", r=6)
    d.text(cx0 + 12, my + 12, "老顾客会员", "serif", 16, RED, weight=800, role="body")
    d.text(cx0 + 12, my + 33, "自愿加入，不加也能点单", "sans", 8, MUTE, role="body")
    rate, val = int(shop.get("points_per_yuan", 1)), int(shop.get("points_value", 100))
    bd, bm = int(shop.get("birthday_coupon", 800)), int(shop.get("birthday_min_spend", 2000))
    perks = [f"1 元积 {rate} 分，{val} 分抵 1 元", f"生日月送 {y(bd)} 元券，满 {y(bm)} 元可用",
             "提醒只按你选的方式发，随时一键退订"]
    yy = my + 52
    for pk in perks:
        d.circle(cx0 + 15, yy + 5.5, 1.8, RED)
        yy = d.text(cx0 + 21, yy, pk, "sans", 9, INK, weight=500, max_w=cw - 33, lh=1.45, role="body") + 6
    d.text(cx0 + 12, my + 160, "下单页点「加入会员」", "serif", 10, RED, weight=800, role="body")
    # footer
    fy = 554
    d.line(L, fy - 6, R, fy - 6, "#e3d3bb", 0.6)
    d.text(L, fy, f"营业时间　{shop['hours']}", "sans", 8, INK, weight=500, role="body")
    d.text(L, fy + 12, shop["address"], "sans", 7, MUTE, max_w=300, role="small")
    if ai:
        d.text(L, H - BLEED - SAFE - 6, "图中菜品为AI生成示意图，以店内实物为准", "sans", 4.5, MUTE, role="ai_note")
    return d


# ---------------------------------------------------------------- print: A3 menu (prices live from db)
CATS = ["面", "套餐", "小菜", "加料", "饮品"]


def _menu_col(d: Doc, cats, by, x0, yy, colw, k) -> float:
    for c in cats:
        d.text(x0, yy, c, "brush", 13 * k, RED, role="title")
        d.line(x0 + 18 * k, yy + 7.5 * k, x0 + colw, yy + 7.5 * k, "#e0cdb2", 0.4)
        yy += 19 * k
        for m in by[c]:
            name = m["name"]
            d.text(x0, yy, name, "serif", 7 * k, INK, weight=700, role="body")
            tx = x0 + d.measure(name, "serif", 7 * k, 700) + 2
            tags = (["招牌"] if m["signature"] else []) + (["素"] if m["veg"] else []) + \
                   (["微辣"] if m["spicy"] == 1 else ["辣"] if m["spicy"] >= 2 else [])
            for t in tags:
                ts = 3.4 * k
                tw = d.measure(t, "sans", ts, 600) + 2.4
                col = RED if t == "招牌" else "#4f7a3a" if t == "素" else "#c0631e"
                d.rect(tx, yy + 1.6 * k, tw, ts + 1.8, None, r=1, stroke=col, sw=0.25)
                d.text(tx + 1.2, yy + 1.6 * k + 0.5, t, "sans", ts, col, weight=600, role="small")
                tx += tw + 1.5
            pr = y(m["price"])
            d.text(x0 + colw, yy - 0.6, pr, "serif", 8 * k, RED, weight=800, anchor="r", role="body")
            pw = d.measure(pr, "serif", 8 * k, 800)
            d.line(tx + 1, yy + 5.6 * k, x0 + colw - pw - 2, yy + 5.6 * k, "#d8c6ac", 0.25)
            yy += 10 * k
            if m["descr"]:
                yy = d.text(x0, yy, m["descr"], "sans", 4.2 * k, MUTE, max_w=colw - 2, lh=1.35, role="body") + 4.6 * k
            else:
                yy += 2 * k
        yy += 8 * k
    return yy


def menu_board(shop, menu) -> Doc:
    W, H = 297 + 2 * BLEED, 420 + 2 * BLEED
    d = Doc(W, H, MM, BLEED, bg=PAPER, name="菜单_A3", kind="print", safe=BLEED + SAFE + 2)
    L = BLEED + 16
    img, ai = slot_image("hero")
    d.image(img, 0, 0, W, 104, ai=ai, shade=0.95, shade_top=0.3, shade_color=INK, badge_size=4.2, label_pos="tr", focus=(0.5, 0.55))
    d.text(L, 50, shop["name"], "brush", 22, CREAM, role="title")
    d.text(L, 79, "菜单　价格实时同步店内后台", "serif", 6, GOLD, weight=600, role="body", spacing=0.15)
    items = [m for m in menu if m["active"]]
    cats = [c for c in CATS if any(m["category"] == c for m in items)]
    cats += sorted({m["category"] for m in items} - set(CATS))
    by = {c: [m for m in items if m["category"] == c] for c in cats}
    colw = (W - 2 * L - 14) / 2
    top, bottom = 118, H - BLEED - 46
    # choose the column split and the largest type scale that fits above the footer
    best = None
    for k in (1.3, 1.22, 1.15, 1.08, 1.0, 0.93, 0.86, 0.8, 0.74):
        for mask in range(1, 2 ** len(cats) - 1):
            if not mask & 1:
                continue  # 面 always starts the left column
            cols = [[c for i, c in enumerate(cats) if mask >> i & 1], [c for i, c in enumerate(cats) if not mask >> i & 1]]
            probe = Doc(W, H, MM, BLEED, kind="print")
            hs = [_menu_col(probe, cc, by, 0, top, colw, k) for cc in cols]
            if max(hs) <= bottom and (best is None or max(hs) < best[2]):
                best = (k, cols, max(hs))
        if best:
            break
    k, cols, _ = best or (0.74, [cats[:2], cats[2:]], 0)
    for ci, cc in enumerate(cols):
        _menu_col(d, cc, by, L + ci * (colw + 14), top, colw, k)
    fy = H - BLEED - 40
    d.line(L, fy, W - L, fy, "#e0cdb2", 0.4)
    d.text(L, fy + 4, "价格单位：元。面和酱含小麦、大豆；鱼籽类含鱼；卤蛋、煎蛋含蛋。有过敏请先告诉店员。", "sans", 3.6,
           MUTE, max_w=W - 2 * L - 34, role="body")
    d.text(L, fy + 11, f"营业时间 {shop['hours']}　　扫桌码点单，可堂食可打包", "sans", 3.6, MUTE, role="body")
    d.text(L, fy + 18, f"价格更新于 {date.today().isoformat()}，以店内后台为准", "sans", 3.2, MUTE, role="small")
    d.qr(order_url(), W - L - 26, fy + 3, 26, fg=INK, bg=PAPER)
    if ai:
        d.text(L, fy + 25, "顶部菜品图为AI生成示意图，以实物为准", "sans", 3.2, MUTE, role="ai_note")
    return d


# ---------------------------------------------------------------- social: 6 × 1242×1656
SW, SH = 1242, 1656


def _sframe(d: Doc, page: int, shop, dark=False, ai=False):
    c = CREAM if dark else MUTE
    d.text(70, SH - 92, shop["name"], "brush", 40, c, role="small")
    d.text(SW - 70, SH - 86, f"{page} / 6", "sans", 30, c, weight=500, anchor="r", role="small")
    if ai:
        d.text(70, SH - 44, "图片为AI生成示意图，以店内实物为准", "sans", 23, c, role="ai_note")


def social_pages(shop, menu) -> list[Doc]:
    out = []
    p = lambda n: y(item_price(menu, n))  # noqa: E731
    # 1 cover
    d = Doc(SW, SH, 1, bg=INK, name="小红书1_封面", kind="social", safe=56)
    img, ai = slot_image("hero")
    d.image(img, 0, 0, SW, 1260, ai=ai, shade=1.0, shade_top=0.4, label_pos="tr", badge_size=30)
    d.rect(70, 820, 210, 64, RED, r=32)
    d.text(175, 829, "老街小店", "sans", 36, "#ffffff", weight=700, anchor="m", role="body")
    d.text(62, 900, "一碗", "brush", 120, CREAM, role="title")
    d.text(62, 1030, "鱼籽炸酱面", "brush", 190, CREAM, role="title")
    d.text(70, 1290, "现炒肉末炸酱 · 橙色鱼籽 · 手工碱水面", "serif", 44, GOLD, weight=700, role="body")
    d.text(70, 1370, f"招牌 {p('鱼籽炸酱面')} 元一碗，坐下扫码点单", "sans", 38, CREAM, weight=500, role="body")
    _sframe(d, 1, shop, dark=True, ai=ai)
    out.append(d)
    # 2 signature
    d = Doc(SW, SH, 1, bg=PAPER, name="小红书2_招牌面", kind="social", safe=56)
    img, ai = slot_image("bowl2")
    d.image(img, 0, 0, SW, 900, ai=ai, label_pos="tr", badge_size=30)
    d.text(70, 950, "招牌", "sans", 40, RED, weight=800, role="body", spacing=0.3)
    d.text(70, 1000, "鱼籽炸酱面", "brush", 120, INK, role="title")
    d.text(SW - 70, 1030, f"{p('鱼籽炸酱面')}元", "serif", 80, RED, weight=800, anchor="r", role="title")
    pts = ["面：手工碱水面，煮好过一道凉水", "酱：肉末加黄酱甜面酱，小火现炒", "籽：橙色鱼籽铺在面上，拌开每口都有",
           f"想多点鱼籽：双份鱼籽 {p('双份鱼籽炸酱面')} 元"]
    for i, t in enumerate(pts):
        d.circle(86, 1188 + i * 76, 9, GOLD)
        d.text(110, 1166 + i * 76, t, "sans", 40, INK, weight=500, role="body")
    _sframe(d, 2, shop, ai=ai)
    out.append(d)
    # 3 how to mix
    d = Doc(SW, SH, 1, bg="#2b1d14", name="小红书3_怎么拌", kind="social", safe=56)
    img, ai = slot_image("mix")
    d.image(img, 0, 0, SW, 760, ai=ai, label_pos="tr", badge_size=30)
    d.text(70, 810, "怎么拌才好吃", "brush", 110, CREAM, role="title")
    steps = [("先拨", "把鱼籽和炸酱拨到面中间，不要一下子搅散"),
             ("再挑", "筷子从碗底往上挑，拌二十来下，酱均匀挂在面上"),
             ("后加", "喜欢酸的加一勺醋，喜欢辣的加一点辣油")]
    for i, (k, t) in enumerate(steps):
        yy = 990 + i * 170
        d.rect(70, yy, SW - 140, 140, "#3a2a1e", r=24)
        d.circle(150, yy + 70, 50, GOLD)
        d.ctext(150, yy + 70, k, "brush", 42, INK)
        d.text(230, yy + 30, t, "sans", 38, CREAM, weight=500, max_w=SW - 140 - 200, lh=1.4, role="body")
    _sframe(d, 3, shop, dark=True, ai=ai)
    out.append(d)
    # 4 sides & drinks (prices from menu)
    d = Doc(SW, SH, 1, bg=PAPER, name="小红书4_小菜饮品", kind="social", safe=56)
    img, ai = slot_image("sides")
    d.image(img, 0, 0, SW, 760, ai=ai, label_pos="tr", badge_size=30)
    d.text(70, 800, "配一碟小菜", "brush", 100, INK, role="title")
    items = [m for m in menu if m["category"] in ("小菜", "饮品") and m["active"]]
    for i, m in enumerate(items[:8]):
        cx = 70 + (i % 2) * 560
        yy = 960 + (i // 2) * 120
        d.text(cx, yy, m["name"], "serif", 44, INK, weight=700, role="body")
        d.text(cx + 500, yy + 2, f"{y(m['price'])}元", "serif", 42, RED, weight=800, anchor="r", role="body")
        if m["descr"]:
            d.text(cx, yy + 56, m["descr"], "sans", 26, MUTE, max_w=480, max_lines=1, role="small")
    _sframe(d, 4, shop, ai=ai)
    out.append(d)
    # 5 store, location, hours
    d = Doc(SW, SH, 1, bg=INK, name="小红书5_门店和营业时间", kind="social", safe=56)
    img, ai1 = slot_image("storefront")
    img2, ai2 = slot_image("interior")
    d.image(img, 0, 0, SW, 700, ai=ai1, label_pos="tr", badge_size=30)
    d.image(img2, 70, 640, 520, 400, ai=ai2, r=20, badge_size=26)
    d.text(640, 730, "在老街", "brush", 96, CREAM, role="title")
    d.text(640, 850, "一家小小的面馆", "serif", 46, GOLD, weight=700, role="body")
    d.text(640, 930, "门口能看到后厨现煮现拌", "sans", 34, CREAM, max_w=540, role="body")
    info = [("地址", shop["address"]), ("营业", shop["hours"]), ("方式", "堂食 / 打包，坐下扫桌码点单")]
    for i, (k, v) in enumerate(info):
        yy = 1110 + i * 120
        d.rect(70, yy, 110, 56, GOLD, r=28)
        d.text(125, yy + 8, k, "sans", 32, INK, weight=700, anchor="m", role="body")
        d.text(210, yy + 6, v, "sans", 36, CREAM, weight=500, max_w=SW - 280, lh=1.35, max_lines=2, role="body")
    _sframe(d, 5, shop, dark=True, ai=ai1 or ai2)
    out.append(d)
    # 6 how to order + members
    d = Doc(SW, SH, 1, bg=RED, name="小红书6_扫码点单和会员", kind="social", safe=56)
    d.text(70, 110, "坐下扫一扫", "brush", 150, "#ffffff", role="title")
    d.text(70, 300, "点单不用排队，后厨马上收到", "serif", 50, CREAM, weight=700, role="body")
    d.rect(70, 420, SW - 140, 620, PAPER, r=36)
    d.qr(order_url(), 120, 480, 300, fg=INK, bg=PAPER)
    d.text(120, 800, "示意：店里每张桌上都有", "sans", 28, MUTE, role="small")
    d.text(120, 840, "桌码，扫码自动带桌号", "sans", 28, MUTE, role="small")
    for i, t in enumerate(["扫桌码", "选面下单", "后厨出餐", "按桌号送到"]):
        yy = 490 + i * 120
        d.circle(500, yy + 32, 30, GOLD)
        d.ctext(500, yy + 32, str(i + 1), "serif", 38, "#ffffff", weight=800)
        d.text(550, yy + 6, t, "serif", 46, INK, weight=700, role="body")
    rate, val = int(shop.get("points_per_yuan", 1)), int(shop.get("points_value", 100))
    d.text(70, 1100, "老顾客会员 · 自愿加入", "serif", 50, "#ffffff", weight=800, role="body")
    perks = [f"消费 1 元积 {rate} 分，{val} 分抵 1 元", f"生日当月送 {y(int(shop.get('birthday_coupon', 800)))} 元券",
             "提醒只按你选的方式发，随时一键退订"]
    for i, t in enumerate(perks):
        d.text(90, 1190 + i * 66, "· " + t, "sans", 38, CREAM, weight=500, role="body")
    _sframe(d, 6, shop, dark=True, ai=False)
    out.append(d)
    return out


# ---------------------------------------------------------------- checks
def preflight(d: Doc, profile: str) -> dict:
    """Automated print/readability/AI-label checks from the layout records."""
    lim = MIN_TEXT[profile]
    issues = []
    unit = "mm" if d.kind == "print" else "px"
    if d.kind == "print":
        x0, y0, x1, y1 = d.trim
        sx0, sy0, sx1, sy1 = x0 + SAFE, y0 + SAFE, x1 - SAFE, y1 - SAFE
        for t in d.texts:
            if t["x"] < sx0 - 0.01 or t["y"] < sy0 - 0.01 or t["x"] + t["w"] > sx1 + 0.01 or t["y"] + t["h"] > sy1 + 0.01:
                issues.append(f"文字「{t['text'][:12]}」离裁切线不足 {SAFE:g} mm")
    else:
        for t in d.texts:
            if t["x"] < 40 or t["x"] + t["w"] > d.w - 40 or t["y"] < 30 or t["y"] + t["h"] > d.h - 20:
                issues.append(f"文字「{t['text'][:12]}」太靠边，平台裁切可能切掉")
    tx = [t for t in d.texts if t["role"] != "ai_badge"]
    for i, a in enumerate(tx):
        for b2 in tx[i + 1:]:
            ox = min(a["x"] + a["w"], b2["x"] + b2["w"]) - max(a["x"], b2["x"])
            oy = min(a["y"] + a["h"], b2["y"] + b2["h"]) - max(a["y"], b2["y"])
            if ox > 0.5 and oy > 0.25 * min(a["h"], b2["h"]):
                issues.append(f"文字重叠：「{a['text'][:8]}」和「{b2['text'][:8]}」")
    small = []
    for t in d.texts:
        need = lim.get(t["role"], lim["body"])
        if t["size"] + 1e-6 < need:
            small.append(f"「{t['text'][:10]}」{t['size']:.1f}{unit} < {need}{unit}")
    issues += [f"字太小：{s}" for s in small]
    ai_imgs = [i for i in d.images if i["ai"]]
    for i in ai_imgs:
        if not i["badge"]:
            issues.append("有 AI 图片没加「AI生成」角标")
    has_note = any(t["role"] == "ai_note" for t in d.texts)
    has_badge = all(i["badge"] for i in ai_imgs)
    # effective resolution of every placed photo
    lowres = []
    for i in d.images:
        try:
            w_px = Image.open(i["src"]).size[0]
        except Exception:
            continue
        if d.kind == "print":
            eff = w_px / (i["w"] / 25.4)
            if eff < 120:
                lowres.append(f"{Path(i['src']).name} 实际 {eff:.0f} dpi")
    sizes = [t["size"] for t in d.texts if t["role"] not in ("ai_badge",)]
    return {"ok": not issues, "issues": issues, "min_text": round(min(sizes), 1) if sizes else None,
            "unit": unit, "ai_images": len(ai_imgs), "ai_badges_ok": has_badge,
            "ai_note": has_note or not ai_imgs, "lowres": lowres}


# ---------------------------------------------------------------- export
def export_print(d: Doc, out: Path, profile: str) -> dict:
    """PDF with marks (印刷厂用), bleed-size PDF (网印平台用), 300 dpi JPG, editable SVG, web preview."""
    from reportlab.lib.colors import CMYKColor
    from reportlab.pdfgen import canvas

    t0 = time.time()
    im = d.render()
    ai = any(i["ai"] for i in d.images)
    m = aigc.meta("sd-turbo + Real-ESRGAN（图片部分）", d.name, "1") if ai else None
    base = out / d.name
    jpg = base.with_suffix(".jpg")
    aigc.save_jpeg(im, jpg, m, quality=94, dpi=DPI)
    cmyk = out / f".{d.name}_cmyk.jpg"
    im.convert("CMYK").save(cmyk, "JPEG", quality=93, dpi=(DPI, DPI))
    pv = out / f"{d.name}_预览.png"
    prev = im.copy()
    prev.thumbnail((1400, 1400))
    aigc.save_png(prev, pv, m)
    tw, th = d.w - 2 * d.bleed, d.h - 2 * d.bleed
    files = {"jpg": jpg.name, "preview": pv.name}
    for marks in (True, False):
        pad = SLUG if marks else 0
        pw, ph = (d.w + 2 * pad) * MM / DPI * 72, (d.h + 2 * pad) * MM / DPI * 72
        k = 72 / 25.4
        name = f"{d.name}_印刷_带裁切线.pdf" if marks else f"{d.name}_印刷_出血版.pdf"
        c = canvas.Canvas(str(out / name), pagesize=(pw, ph))
        c.setTitle(d.name)
        c.drawImage(str(cmyk), pad * k, pad * k, d.w * k, d.h * k)
        bx0, by0 = pad * k, pad * k
        c.setBleedBox((bx0, by0, bx0 + d.w * k, by0 + d.h * k))
        tx0, ty0 = (pad + d.bleed) * k, (pad + d.bleed) * k
        c.setTrimBox((tx0, ty0, tx0 + tw * k, ty0 + th * k))
        c.setArtBox((tx0, ty0, tx0 + tw * k, ty0 + th * k))
        c.setCropBox((0, 0, pw, ph))
        if marks:
            c.setStrokeColor(CMYKColor(1, 1, 1, 1))  # registration black
            c.setLineWidth(0.25)
            L = 8 * k
            off = (d.bleed + 1.5) * k
            for xx in (tx0, tx0 + tw * k):
                for yy in (ty0, ty0 + th * k):
                    sx = -1 if xx == tx0 else 1
                    sy = -1 if yy == ty0 else 1
                    c.line(xx + sx * off, yy, xx + sx * (off + L), yy)
                    c.line(xx, yy + sy * off, xx, yy + sy * (off + L))
            c.setFont("Helvetica", 6)
            c.setFillColor(CMYKColor(0, 0, 0, 1))
            c.drawString(tx0, 3 * k, f"{d.name}  trim {tw:g}x{th:g} mm  bleed {d.bleed:g} mm  300 dpi  CMYK")
        c.showPage()
        c.save()
        aigc.tag_pdf(out / name, m, d.name)
        files["pdf_marks" if marks else "pdf_bleed"] = name
    cmyk.unlink(missing_ok=True)
    svg = out / f"{d.name}_源文件.svg"
    svg.write_text(d.svg(), "utf-8")
    files["svg"] = svg.name
    pf = preflight(d, profile)
    return {"name": d.name, "kind": "print", "trim_mm": [tw, th], "bleed_mm": d.bleed, "dpi": DPI,
            "px": list(im.size), "ai": ai, "files": files, "preflight": pf, "seconds": round(time.time() - t0, 1)}


def export_social(d: Doc, out: Path) -> dict:
    im = d.render()
    ai = any(i["ai"] for i in d.images)
    m = aigc.meta("sd-turbo + Real-ESRGAN（图片部分）", d.name, "1") if ai else None
    p = out / f"{d.name}.png"
    aigc.save_png(im, p, m)
    j = out / f"{d.name}.jpg"
    aigc.save_jpeg(im, j, m, quality=92)
    (out / f"{d.name}_源文件.svg").write_text(d.svg(1200), "utf-8")
    return {"name": d.name, "kind": "social", "px": list(im.size), "ai": ai,
            "files": {"png": p.name, "jpg": j.name, "svg": f"{d.name}_源文件.svg", "preview": p.name},
            "preflight": preflight(d, "social")}


def label_audit(out: Path, manifest: list[dict]) -> list[dict]:
    """标识自检: every exported file that contains AI imagery must read back implicit labels; visible labels come
    from the layout records (badge on each AI image + a caption line)."""
    rows, seen = [], set()
    for it in manifest:
        for k, fn in it["files"].items():
            if k == "svg" or fn in seen:
                continue
            seen.add(fn)
            r = aigc.read(out / fn)
            implicit = bool(r.get("fields")) and r["fields"].get("Label") == "1"
            explicit = it["preflight"]["ai_badges_ok"] and it["preflight"]["ai_note"]
            need = it["ai"]
            ok = (implicit and explicit) if need else True
            rows.append({"file": fn, "contains_ai": need, "explicit": explicit if need else "无需",
                         "implicit": "、".join(r["where"]) if r["where"] else ("缺失" if need else "无需"),
                         "ok": ok})
    return rows


def build(copy: dict | None = None, progress=None) -> dict:
    db.init()
    shop, menu = db.shop(), db.menu()
    out = data_dir() / "out"
    tmp = data_dir() / f"out_{int(time.time() * 1000)}"
    tmp.mkdir()
    say = progress or (lambda s: None)
    manifest = []
    jobs = [("海报1", lambda: export_print(poster_signature(shop, menu), tmp, "poster")),
            ("海报2", lambda: export_print(poster_order(shop, menu), tmp, "poster")),
            ("菜单", lambda: export_print(menu_board(shop, menu), tmp, "menu"))]
    for i, (n, fn) in enumerate(jobs):
        say(f"正在出 {n}（{i + 1}/9）")
        manifest.append(fn())
    for i, d in enumerate(social_pages(shop, menu)):
        say(f"正在出 小红书第 {i + 1} 张（{i + 4}/9）")
        manifest.append(export_social(d, tmp))
    copy = copy or db.get("o20_copy") or copymod.default_copy(shop, menu)
    cc = copymod.check_copy(copy)
    (tmp / "小红书文案.txt").write_text(f"{copy['xhs_title']}\n\n{copy['xhs_body']}\n\n{copy['xhs_tags']}\n", "utf-8")
    (tmp / "大众点评文案.txt").write_text(f"{copy['dp_title']}\n\n{copy['dp_body']}\n", "utf-8")
    audit = label_audit(tmp, manifest)
    with open(tmp / "标识自检报告.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["文件", "含AI生成图片", "显式标识（角标+说明）", "隐式标识（元数据，读回位置）", "结果"])
        for r in audit:
            w.writerow([r["file"], "是" if r["contains_ai"] else "否", "有" if r["explicit"] is True else r["explicit"],
                        r["implicit"], "通过" if r["ok"] else "不通过"])
    menu_sig = hashlib.sha1(json.dumps([(m["name"], m["price"]) for m in menu], ensure_ascii=False).encode()).hexdigest()[:10]
    info = {"built_ts": time.time(), "items": manifest, "audit": audit, "copy_check": cc,
            "menu_sig": menu_sig, "prices": {m["name"]: m["price"] for m in menu},
            "order_url": order_url(), "shop": shop["name"]}
    (tmp / "manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), "utf-8")
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    say("完成")
    return info


def menu_signature() -> str:
    return hashlib.sha1(json.dumps([(m["name"], m["price"]) for m in db.menu()], ensure_ascii=False)
                        .encode()).hexdigest()[:10]


def make_zip(info: dict, copy_ok: bool) -> bytes:
    out = data_dir() / "out"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for it in info["items"]:
            folder = "1_印刷_海报和菜单" if it["kind"] == "print" else "2_小红书图文"
            for k, fn in it["files"].items():
                if k == "preview":
                    continue
                sub = "源文件/" if k == "svg" else ""
                z.write(out / fn, f"{folder}/{sub}{fn}")
        if copy_ok:
            z.write(out / "小红书文案.txt", "2_小红书图文/小红书文案.txt")
            z.write(out / "大众点评文案.txt", "3_大众点评/大众点评文案.txt")
        z.write(out / "标识自检报告.csv", "标识自检报告.csv")
        z.writestr("给印刷厂.txt", PRINT_NOTE)
        for slot in SLOTS:
            p, ai = slot_image(slot)
            if p.exists():
                z.write(p, f"源文件_图片素材/{slot}{'_AI生成' if ai else '_店主拍摄'}{p.suffix}")
        z.write(ROOT / "common" / "shop" / "fonts" / "NotoSansSC.ttf", "源文件_字体/NotoSansSC.ttf")
        z.write(ROOT / "common" / "shop" / "fonts" / "NotoSerifSC.ttf", "源文件_字体/NotoSerifSC.ttf")
        z.write(ROOT / "common" / "shop" / "fonts" / "MaShanZheng.ttf", "源文件_字体/MaShanZheng.ttf")
        z.writestr("源文件_字体/字体许可.txt", "Noto Sans SC、Noto Serif SC、Ma Shan Zheng 均为 SIL Open Font License 1.1，可免费商用、可随文件分发。")
    return buf.getvalue()


PRINT_NOTE = """给印刷厂的说明
- 海报：A2 竖版 420×594 mm，四边各 3 mm 出血，300 dpi，CMYK。
- 菜单：A3 竖版 297×420 mm，四边各 3 mm 出血，300 dpi，CMYK。
- 「印刷_带裁切线.pdf」：页面外有裁切线，适合线下印刷厂；「印刷_出血版.pdf」：页面就是成品+出血，适合网上印刷平台上传。
- PDF 已设置 TrimBox（成品尺寸）和 BleedBox（出血尺寸）。文字全部离裁切线 6 mm 以上。
- 建议材质：海报 157 g 铜版纸覆哑膜；菜单 250 g 铜版纸过塑或 KT 板。批量前先打一张样确认颜色。
- 图片含 AI 生成内容，画面里已有「AI生成」标识，请勿裁掉；文件元数据里也有标识。
"""


if __name__ == "__main__":
    info = build(progress=print)
    for it in info["items"]:
        print(it["name"], it["preflight"]["ok"], it["preflight"]["issues"][:3], it.get("seconds"))
