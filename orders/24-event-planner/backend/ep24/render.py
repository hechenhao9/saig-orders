# 海报部分参考 37chengshan/saig-24-culture-event-planner engine/poster_gen.py（MIT License，见 ../LICENSE-37chengshan-MIT.txt）的
# “显式角标 + GB 45438-2025 隐式元数据”思路改进：原作二维码是装饰图形、字体只找 macOS 路径；这里改为真实可扫的报名二维码、
# 跨平台中文字体（common/moyi/fonts.py）、程序绘制的红砖立面插画（不用任何外部图片）、A4/A3 可打印 PDF。
"""#24 渲染：海报（PNG + A4/A3 PDF）、活动一页小结（PNG + PDF）、策划案 PDF、签到二维码。"""
from __future__ import annotations

import io
import random
import time
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFilter

from common.moyi import aigc, fonts

PRODUCER = "江岸区墨以文化·活动策划助手"
CREAM = (245, 237, 222)
INK = (43, 37, 34)
BRICK = (150, 60, 43)
TEA = (44, 88, 76)
GOLD = (200, 156, 72)
VERMILION = (196, 58, 38)
MUTE = (112, 100, 92)


def qr_image(data: str, size: int, fg=(0, 0, 0), bg=(255, 255, 255)) -> Image.Image:
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2, box_size=10)
    q.add_data(data)
    q.make(fit=True)
    img = q.make_image(fill_color=fg, back_color=bg).convert("RGB")
    return img.resize((size, size), Image.NEAREST)


def qr_png_bytes(data: str, size: int = 480) -> bytes:
    buf = io.BytesIO()
    qr_image(data, size).save(buf, "PNG")
    return buf.getvalue()


def _wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if draw.textlength(cur + ch, font=font) <= max_w or not cur:
            cur += ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def _record(kind: str, title: str) -> dict:
    return aigc.build_gb45438_record(producer=PRODUCER, model="SAIG24-template-engine/1.0", reserved2=f"kind={kind};title={title[:20]}")


# ------------------------------------------------------------------ 海报
def _bricks(d: ImageDraw.ImageDraw, x0, y0, x1, y1, u, seed=7):
    rnd = random.Random(seed)
    bh, bw, gap = int(15 * u), int(46 * u), max(2, int(1.6 * u))
    d.rectangle([x0, y0, x1, y1], fill=(120, 52, 40))  # mortar
    row = 0
    y = y0
    while y < y1:
        off = 0 if row % 2 == 0 else -bw // 2
        x = x0 + off
        while x < x1:
            j = rnd.randint(-14, 12)
            base = rnd.choice([(158, 64, 46), (146, 58, 42), (166, 72, 50), (138, 54, 40), (170, 80, 56)])
            col = tuple(max(0, min(255, c + j)) for c in base)
            d.rectangle([x + gap, y + gap, x + bw - gap, y + bh - gap], fill=col)
            x += bw
        y += bh
        row += 1


def _arch_window(d, cx, top, w, h, u, line=CREAM):
    """古典复兴式拱窗：半圆拱 + 窗框 + 十字棂 + 窗台。"""
    lw = max(3, int(4 * u))
    r = w // 2
    glass = (56, 40, 36)
    d.rectangle([cx - r, top + r, cx + r, top + h], fill=glass)
    d.pieslice([cx - r, top, cx + r, top + 2 * r], 180, 360, fill=glass)
    d.arc([cx - r, top, cx + r, top + 2 * r], 180, 360, fill=line, width=lw)
    d.line([cx - r, top + r, cx - r, top + h], fill=line, width=lw)
    d.line([cx + r, top + r, cx + r, top + h], fill=line, width=lw)
    d.line([cx, top + lw, cx, top + h], fill=line, width=max(2, lw // 2))
    d.line([cx - r, top + r + (h - r) * 0.45, cx + r, top + r + (h - r) * 0.45], fill=line, width=max(2, lw // 2))
    # 拱心石
    ks = int(10 * u)
    d.polygon([(cx - ks, top - ks // 2), (cx + ks, top - ks // 2), (cx + ks * 0.6, top + ks * 1.2), (cx - ks * 0.6, top + ks * 1.2)], fill=line)
    # 窗台
    d.rectangle([cx - r - int(8 * u), top + h, cx + r + int(8 * u), top + h + int(9 * u)], fill=line)


def poster(plan: dict, signup_url: str, out_png: Path, out_pdf_a4: Path | None = None, out_pdf_a3: Path | None = None,
           phone_png: Path | None = None) -> dict:
    p = plan["event"]
    W, H = 2480, 3508  # A4 @ 300dpi（A3 @ 212dpi）；版式按 1000 × 1414 单位设计
    u = W / 1000
    U = lambda v: int(v * u)  # noqa: E731
    img = Image.new("RGB", (W, H), CREAM)
    d = ImageDraw.Draw(img)
    hero_h = U(560)
    _bricks(d, 0, 0, W, hero_h, u)
    # 立面：檐口线 + 一排拱窗 + 窗台线
    cor_y = U(88)
    d.rectangle([0, cor_y, W, cor_y + U(12)], fill=CREAM)
    d.rectangle([0, cor_y + U(19), W, cor_y + U(23)], fill=CREAM)
    for cx in (150, 383, 616, 849):
        _arch_window(d, U(cx), U(126), U(116), U(172), u)
    d.rectangle([0, U(318), W, U(324)], fill=CREAM)
    # 下半部渐暗，保证标题可读
    shade = Image.new("L", (1, hero_h))
    for y in range(hero_h):
        t = max(0.0, (y - hero_h * 0.48) / (hero_h * 0.52))
        shade.putpixel((0, y), int(238 * min(1.0, t ** 0.9)))
    shade = shade.resize((W, hero_h))
    dark = Image.new("RGB", (W, hero_h), (40, 20, 16))
    hero = img.crop((0, 0, W, hero_h))
    img.paste(Image.composite(dark, hero, shade), (0, 0))
    d = ImageDraw.Draw(img)

    # 顶部：主办 + 印章
    f_eye = fonts.pil(U(26), "bold")
    d.text((U(60), U(32)), f"{p['host']}  ·  在地文化活动", font=f_eye, fill=CREAM)
    seal = U(84)
    sx, sy = W - U(60) - seal, U(18)
    d.rounded_rectangle([sx, sy, sx + seal, sy + seal], radius=U(8), fill=VERMILION)
    d.rounded_rectangle([sx + U(6), sy + U(6), sx + seal - U(6), sy + seal - U(6)], radius=U(5), outline=CREAM, width=max(2, U(2)))
    f_seal = fonts.pil(U(27), "bold")
    for i, t in enumerate(["江岸", "老街"]):
        tw = d.textlength(t, font=f_seal)
        d.text((sx + (seal - tw) / 2, sy + U(10) + i * U(32)), t, font=f_seal, fill=CREAM)

    # 标题（“——”前为主标题，后为副标题）
    parts = [x for x in p["title"].replace("——", "\n").replace("—", "\n").split("\n") if x.strip()]
    t1 = parts[0]
    t2 = parts[1] if len(parts) > 1 else ""
    f_t1 = fonts.pil(U(88), "bold")
    while d.textlength(t1, font=f_t1) > W - U(120) and f_t1.size > 40:
        f_t1 = fonts.pil(f_t1.size - 6, "bold")
    f_t2 = fonts.pil(U(54), "bold")
    while t2 and d.textlength(t2, font=f_t2) > W - U(120) and f_t2.size > 30:
        f_t2 = fonts.pil(f_t2.size - 4, "bold")
    ty = hero_h - U(204 if t2 else 150)
    d.text((U(60), ty), t1, font=f_t1, fill=CREAM)
    if t2:
        d.text((U(62), ty + U(104)), t2, font=f_t2, fill=(240, 200, 120))
    d.rectangle([U(60), hero_h - U(30), U(160), hero_h - U(24)], fill=GOLD)

    # 日期带
    band_y, band_h = hero_h, U(122)
    d.rectangle([0, band_y, W, band_y + band_h], fill=TEA)
    y, m, dd = p["date"].split("-")
    f_big = fonts.pil(U(78), "bold")
    f_mid = fonts.pil(U(32), "bold")
    date_txt = f"{int(m)}.{int(dd)}"
    d.text((U(60), band_y + U(16)), date_txt, font=f_big, fill=CREAM)
    dx = U(60) + d.textlength(date_txt, font=f_big) + U(28)
    d.text((dx, band_y + U(20)), f"{y} · {plan['weekday']}", font=f_mid, fill=(214, 232, 220))
    d.text((dx, band_y + U(62)), f"{p['start']} – {p['end']}", font=f_mid, fill=CREAM)
    fee = "免费 · 需报名" if not p["fee"] else f"{p['fee']:g} 元 / 人"
    f_tag = fonts.pil(U(30), "bold")
    tag = f"限 {p['capacity']} 人  ·  {fee}"
    tw = d.textlength(tag, font=f_tag)
    tx = W - U(60) - tw - U(48)
    d.rounded_rectangle([tx, band_y + U(34), W - U(60), band_y + U(88)], radius=U(27), fill=CREAM)
    d.text((tx + U(24), band_y + U(42)), tag, font=f_tag, fill=TEA)

    # 正文左栏：一句话 + 路线
    top = band_y + band_h + U(44)
    lx = U(60)
    card_w = U(320)
    col_w = W - U(60) - card_w - U(50) - lx
    f_lead = fonts.pil(U(32), "bold")
    f_body = fonts.pil(U(26))
    f_lab = fonts.pil(U(24), "bold")
    yy = top
    for ln in _wrap(d, p["theme"], f_lead, col_w)[:2]:
        d.text((lx, yy), ln, font=f_lead, fill=INK)
        yy += U(46)
    yy += U(18)
    stops = [s["name"].split("（")[0].replace("汉口", "") for s in plan.get("stops", [])]
    if stops:
        d.text((lx, yy), "漫步路线", font=f_lab, fill=BRICK)
        yy += U(42)
        step = U(44)
        x_dot = lx + U(14)
        d.line([x_dot, yy + U(16), x_dot, yy + U(16) + step * (len(stops) - 1)], fill=GOLD, width=max(3, U(4)))
        for i, s in enumerate(stops):
            cy = yy + U(16) + i * step
            r = U(10)
            d.ellipse([x_dot - r, cy - r, x_dot + r, cy + r], fill=BRICK if i else TEA, outline=CREAM, width=max(2, U(3)))
            d.text((x_dot + U(30), cy - U(17)), s, font=f_body, fill=INK)
        yy += step * (len(stops) - 1) + U(44)
        d.text((x_dot + U(30), yy - U(6)), "→ 回到工坊：拓印 2 张老街明信片", font=f_body, fill=TEA)
        yy += U(50)
    else:
        for ln in ["主题分享 · 对谈", "互动问答 · 茶歇"]:
            d.text((lx, yy), ln, font=f_body, fill=INK)
            yy += U(40)

    # 右栏：二维码卡片
    cx0 = W - U(60) - card_w
    cy0 = top - U(6)
    card_h = U(412)
    sh = Image.new("RGBA", (card_w + U(40), card_h + U(40)), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([U(20), U(24), card_w + U(20), card_h + U(24)], radius=U(22), fill=(60, 30, 20, 70))
    sh = sh.filter(ImageFilter.GaussianBlur(U(10)))
    img.paste(sh, (cx0 - U(20), cy0 - U(20)), sh)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([cx0, cy0, cx0 + card_w, cy0 + card_h], radius=U(22), fill=(255, 255, 255))
    qs = U(250)
    q = qr_image(signup_url, qs, fg=INK)
    img.paste(q, (cx0 + (card_w - qs) // 2, cy0 + U(26)))
    f_cta = fonts.pil(U(38), "bold")
    cta = "扫码报名"
    d.text((cx0 + (card_w - d.textlength(cta, font=f_cta)) / 2, cy0 + U(284)), cta, font=f_cta, fill=BRICK)
    f_s = fonts.pil(U(20))
    for i, t in enumerate(["满员自动候补 · 有人取消即递补", "报名后自动提醒 · 可一键取消"]):
        d.text((cx0 + (card_w - d.textlength(t, font=f_s)) / 2, cy0 + U(338) + i * U(30)), t, font=f_s, fill=MUTE)
    f_url = fonts.pil(U(17))
    url_t = signup_url.replace("https://", "").replace("http://", "")
    while d.textlength(url_t, font=f_url) > card_w - U(24) and f_url.size > 10:
        f_url = fonts.pil(f_url.size - 2)
    d.text((cx0 + (card_w - d.textlength(url_t, font=f_url)) / 2, cy0 + card_h + U(10)), url_t, font=f_url, fill=TEA)

    # 集合 / 地点（通栏）
    vy = max(yy, cy0 + card_h + U(44))
    d.rounded_rectangle([lx, vy, W - lx, vy + U(112)], radius=U(14), fill=(236, 226, 208))
    d.text((lx + U(24), vy + U(16)), "集合 / 地点", font=f_lab, fill=BRICK)
    for i, ln in enumerate(_wrap(d, p["venue"], f_body, W - 2 * lx - U(48))[:2]):
        d.text((lx + U(24), vy + U(48) + i * U(30)), ln, font=f_body, fill=INK)

    # 页脚（右下角留给 AI 标识）
    fy = H - U(92)
    f_foot = fonts.pil(U(19))
    foot = [f"报名信息仅用于本次活动的确认、提醒和签到，活动结束 {p['purge_days']} 天后删除。",
            ("讲解史实均有公开出处，见报名页与导览折页。" if stops else "主讲内容涉及史实处均注明出处。") + f"  主办：{p['host']}"]
    for i, t in enumerate(foot):
        d.text((lx, fy + i * U(30)), t, font=f_foot, fill=MUTE)

    # 显式 AI 标识（字高 ≥ 短边 5%）+ 隐式元数据
    img = aigc.add_visible_label(img, "AI生成", position="br", style="dark", scale=0.62)
    rec = _record("poster", p["title"])
    out_png = Path(out_png)
    aigc.write_implicit_metadata(img, out_png, rec)
    res = {"png": str(out_png), "size": [W, H], "aigc": rec, "url": signup_url}
    if phone_png:
        small = img.resize((1240, 1754), Image.LANCZOS)
        aigc.write_implicit_metadata(small, Path(phone_png), rec)
        res["phone_png"] = str(phone_png)
    for out, size_mm in ((out_pdf_a4, (210, 297)), (out_pdf_a3, (297, 420))):
        if out:
            _image_pdf(img, Path(out), size_mm, f"海报 · {p['title']}", rec)
    return res


def _image_pdf(img: Image.Image, out: Path, size_mm, title: str, rec: dict):
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    out.parent.mkdir(parents=True, exist_ok=True)
    w, h = size_mm[0] * mm, size_mm[1] * mm
    c = canvas.Canvas(str(out), pagesize=(w, h))
    c.setTitle(title)
    c.setAuthor(PRODUCER)
    c.setSubject("AI生成合成内容（GB 45438-2025）")
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    buf.seek(0)
    c.drawImage(ImageReader(buf), 0, 0, w, h)
    c.showPage()
    c.save()
    aigc.write_pdf_metadata(out, rec)


# ------------------------------------------------------------------ 一页小结
def suggestions(s: dict, plan: dict) -> list[str]:
    out = []
    if s["confirmed"] and s["attendance_rate"] < 80:
        out.append(f"到场率 {s['attendance_rate']}% 偏低：下次把 T-2 小时提醒改为 T-3 小时，并在 T-1 天提醒里加“不能来请一键取消”。")
    elif s["confirmed"]:
        out.append(f"到场率 {s['attendance_rate']}%，提醒节奏有效，下次沿用 {'、'.join(lab for lab in plan.get('_offset_labels', [])) or '现有'} 提醒。")
    if s["ever_waitlisted"]:
        out.append(f"共有 {s['ever_waitlisted']} 人进过候补、{s['promoted']} 人转正：需求大于名额，可考虑加开一场或把名额增加到 {s['capacity'] + max(2, s['waitlist_now'])} 人（需相应增加讲解员和押队员）。")
    if s["cancelled"]:
        out.append(f"{s['cancelled']} 人在线取消，名额均自动让给候补；保留一键取消入口。")
    tags = dict(s["tags"])
    if tags.get("讲解太短") or tags.get("想多听历史"):
        out.append("有人反馈讲解时间不够：可把漫步段延长 10 分钟，或减少 1 个站点。")
    if tags.get("站太久累") or tags.get("路线太长"):
        out.append("有人反馈体力消耗大：每站增设可坐的休息点，或把路线缩短为 4 站。")
    if tags.get("手作好玩"):
        out.append("拓印工坊反馈好：可做成固定环节，并把作品做成下次活动的宣传素材（需作者同意）。")
    if s["needs"]:
        out.append(f"{s['needs']} 位报名者提出了协助需求，下次踩线时继续标注台阶与平路短线。")
    if s.get("rating_avg") is not None and s["rating_avg"] < 4:
        out.append("平均评分低于 4 分，建议逐条查看反馈原文并在下次策划时调整流程。")
    if s["msgs_queued"]:
        out.append(f"{s['msgs_queued']} 封邮件因未配置邮箱服务器停在“待发”：下次活动前配置 SMTP，或只用站内信。")
    return out[:6] or ["本场数据不足以给出建议。"]


def summary_png(event: dict, s: dict, out_png: Path, out_pdf: Path | None = None) -> dict:
    p = event["plan"]["event"]
    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), (250, 246, 238))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 210], fill=BRICK)
    d.text((60, 42), "活动一页小结", font=fonts.pil(30, "bold"), fill=(240, 200, 120))
    tf = fonts.pil(44, "bold")
    title = p["title"]
    while d.textlength(title, font=tf) > W - 120 and tf.size > 26:
        tf = fonts.pil(tf.size - 2, "bold")
    d.text((60, 88), title, font=tf, fill=CREAM)
    d.text((60, 152), f"{p['date']}（{event['plan']['weekday']}）{p['start']}–{p['end']} · {p['host']}", font=fonts.pil(24), fill=(236, 214, 200))
    kpis = [("报名人数", f"{s['total_signups']}", "含候补与已取消"), ("确认人数", f"{s['confirmed']}", f"名额 {s['capacity']}" + (f"，含现场递补 {s.get('walk_in', 0)}" if s.get("walk_in") else "")),
            ("到场率", f"{s['attendance_rate']:g}%", f"签到 {s['checked_in']} 人"),
            ("候补 / 转正", f"{s['ever_waitlisted']} / {s['promoted'] + s.get('walk_in', 0)}", "进过候补 / 转正（自动 + 现场）"),
            ("取消", f"{s['cancelled']}", "在线一键取消"),
            ("满意度", f"{s['rating_avg']:.1f}" if s["rating_avg"] is not None else "—", f"{s['feedback_n']} 份匿名反馈")]
    bw, bh, gx, gy = 356, 150, 26, 24
    for i, (k, v, sub) in enumerate(kpis):
        x = 60 + (i % 3) * (bw + gx)
        y = 250 + (i // 3) * (bh + gy)
        d.rounded_rectangle([x, y, x + bw, y + bh], radius=16, fill=(255, 255, 255), outline=(230, 220, 205), width=2)
        d.text((x + 24, y + 18), k, font=fonts.pil(24), fill=MUTE)
        d.text((x + 24, y + 52), v, font=fonts.pil(56, "bold"), fill=TEA if i != 2 else BRICK)
        d.text((x + 24, y + 116), sub, font=fonts.pil(19), fill=MUTE)
    # 漏斗
    y0 = 250 + 2 * (bh + gy) + 20
    d.text((60, y0), "报名 → 确认 → 到场", font=fonts.pil(28, "bold"), fill=INK)
    mx = max(1, s["total_signups"])
    for i, (k, v, col) in enumerate([("报名", s["total_signups"], (190, 170, 150)), ("确认", s["confirmed"], TEA), ("到场", s["checked_in"], BRICK)]):
        y = y0 + 52 + i * 50
        d.text((60, y + 4), k, font=fonts.pil(24), fill=INK)
        L = int(560 * v / mx)
        d.rounded_rectangle([130, y, 130 + max(L, 6), y + 36], radius=8, fill=col)
        d.text((140 + max(L, 6), y + 4), str(v), font=fonts.pil(24, "bold"), fill=INK)
    # 评分分布
    rx = 800
    d.text((rx, y0), "评分分布（1–5 分）", font=fonts.pil(28, "bold"), fill=INK)
    mr = max(1, max(s["rating_dist"]))
    for k in range(5):
        x = rx + k * 76
        v = s["rating_dist"][k]
        hh = int(120 * v / mr)
        base = y0 + 200
        d.rectangle([x, base - hh, x + 50, base], fill=GOLD if k >= 3 else (210, 190, 160))
        d.text((x + 16, base + 6), str(k + 1), font=fonts.pil(22), fill=MUTE)
        d.text((x + 16, base - hh - 30), str(v), font=fonts.pil(22, "bold"), fill=INK)
    # 反馈标签与原话
    y = y0 + 250
    d.text((60, y), "参与者反馈", font=fonts.pil(28, "bold"), fill=INK)
    y += 48
    x = 60
    for t, n in s["tags"][:8]:
        lab = f"{t} × {n}"
        f = fonts.pil(22)
        w = d.textlength(lab, font=f) + 32
        if x + w > W - 60:
            x, y = 60, y + 46
        d.rounded_rectangle([x, y, x + w, y + 36], radius=18, fill=(234, 242, 236))
        d.text((x + 16, y + 5), lab, font=f, fill=TEA)
        x += w + 12
    y += 56
    for c in s["comments"][:3]:
        for ln in _wrap(d, f"“{c}”", fonts.pil(22), W - 140)[:2]:
            d.text((80, y), ln, font=fonts.pil(22), fill=MUTE)
            y += 32
        y += 6
    # 建议
    y += 16
    d.text((60, y), "下次怎么做", font=fonts.pil(28, "bold"), fill=INK)
    y += 48
    for i, sug in enumerate(s["suggestions"], 1):
        lines = _wrap(d, sug, fonts.pil(23), W - 170)
        d.ellipse([62, y + 4, 90, y + 32], fill=BRICK)
        d.text((70 if i < 10 else 66, y + 4), str(i), font=fonts.pil(20, "bold"), fill=CREAM)
        for ln in lines[:3]:
            d.text((106, y), ln, font=fonts.pil(23), fill=INK)
            y += 34
        y += 10
        if y > H - 240:
            break
    # 页脚
    fy = H - 150
    d.line([60, fy, W - 60, fy], fill=(220, 208, 190), width=2)
    priv = ("报名个人信息已删除，本页只用统计数字。" if s["purged"] else
            f"本页不含任何个人信息；本活动报名数据将在活动结束 {event['purge_days']} 天后自动删除。")
    d.text((60, fy + 20), priv, font=fonts.pil(21), fill=MUTE)
    d.text((60, fy + 54), f"提醒发送：站内信/邮件 已发 {s['msgs_sent']} 条 · 待发 {s['msgs_queued']} 条 · 失败 {s['msgs_failed']} 条 · 生成于 {time.strftime('%Y-%m-%d %H:%M')}",
           font=fonts.pil(21), fill=MUTE)
    img = aigc.add_visible_label(img, "AI生成", position="br", style="dark", scale=0.55)
    rec = _record("summary", p["title"])
    aigc.write_implicit_metadata(img, Path(out_png), rec)
    if out_pdf:
        _image_pdf(img, Path(out_pdf), (210, 297), f"一页小结 · {p['title']}", rec)
    return {"png": str(out_png), "pdf": str(out_pdf) if out_pdf else None}


# ------------------------------------------------------------------ 策划案 PDF
def plan_pdf(plan: dict, out: Path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fn, fb = fonts.reportlab("sans"), fonts.reportlab("bold")
    st = lambda size, bold=False, color=colors.black, lead=None: ParagraphStyle("x", fontName=fb if bold else fn, fontSize=size, leading=lead or size * 1.45, textColor=color, wordWrap="CJK")  # noqa: E731
    H1, H2, B, S = st(18, True, colors.HexColor("#963C2B")), st(12.5, True, colors.HexColor("#2C584C")), st(9.5), st(8.5, color=colors.HexColor("#6b625c"))
    p, b = plan["event"], plan["budget"]
    out = Path(out)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"策划案 · {p['title']}", author=PRODUCER, subject="AI生成合成内容（GB 45438-2025）")
    E = [Paragraph(f"{p['title']} · 活动策划案", H1), Paragraph(f"【AI 生成】{plan['aigc']}", S), Spacer(0, 4)]

    def table(rows, widths, num_cols=()):
        data = [[Paragraph(str(c), st(8.8, i == 0)) for c in r] for i, r in enumerate(rows)]
        t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
        sty = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9cfc2")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3ebdd")),
               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
        t.setStyle(TableStyle(sty))
        return t

    info = [["项目", "内容"], ["时间", f"{p['date']}（{plan['weekday']}）{p['start']}–{p['end']}，{p['minutes']} 分钟"], ["地点", p["venue"]],
            ["人数", f"{p['capacity']} 人；工作人员 {plan['staff']} 人，分 {plan['groups']} 组"], ["对象", p["audience"]],
            ["费用", "免费" if not p["fee"] else f"{p['fee']:g} 元/人"], ["主题", p["theme"]]]
    E += [table(info, [22, 156]), Spacer(0, 6), Paragraph("一、筹备排期", H2)]
    E.append(table([["节点", "日期", "事项", "负责"]] + [[r["day"], f"{r['date']} {r['weekday']}", r["task"], r["owner"]] for r in plan["prep"]], [16, 33, 103, 26]))
    E += [Spacer(0, 6), Paragraph("二、当天分钟级流程", H2)]
    E.append(table([["时间", "分钟", "环节", "负责", "要点"]] + [[f"{r['start']}–{r['end']}", r["minutes"], r["segment"] + ("（工作人员）" if r["staff_only"] else ""), r["owner"], r["detail"]] for r in plan["run_of_show"]], [26, 11, 32, 22, 87]))
    if plan["stops"]:
        E += [Spacer(0, 6), Paragraph("漫步路线与讲解要点（方括号为出处编号，见文末）", H2)]
        for i, (s, w) in enumerate(zip(plan["stops"], plan["walk"]), 1):
            E.append(Paragraph(f"<b>{i}. {s['name']}</b>（{s['street']}）讲解 {w['talk_min']} 分钟" + (f"，步行约 {w['walk_after_min']} 分钟" if w["walk_after_min"] else ""), B))
            for pt in s["points"]:
                E.append(Paragraph(f"· {pt['text']} [{','.join(pt['src'])}]", S))
    E += [Spacer(0, 6), Paragraph("三、人员分工", H2), table([["岗位", "人数", "职责"]] + [[r["role"], r["count"], r["duties"]] for r in plan["roles"]], [36, 12, 130])]
    E += [Spacer(0, 6), Paragraph("四、物料清单", H2), table([["类别", "物料", "数量", "负责"]] + [[m["cat"], m["item"], m["qty"], m["owner"]] for m in plan["materials"]], [16, 106, 30, 26])]
    rows = [["类别", "项目", "单价（元）", "数量", "小计（元）"]] + [[r["cat"], r["item"], f"{r['unit_price']:.2f}", f"{r['qty']} {r['unit']}", f"{r['subtotal']:.2f}"] for r in b["items"]]
    rows += [["", "小计", "", "", f"{b['subtotal']:.2f}"], ["", "不可预见费（10%）", "", "", f"{b['contingency']:.2f}"], ["", "合计", "", "", f"{b['total']:.2f}"]]
    E += [Spacer(0, 6), Paragraph("五、预算", H2), table(rows, [14, 92, 24, 22, 26]), Paragraph(f"人均 {b['per_capita']:.2f} 元。{b['note']}", S)]
    E += [Spacer(0, 6), Paragraph("六、应急预案", H2), table([["风险", "触发条件", "处置", "负责"]] + [[r["risk"], r["trigger"], r["action"], r["owner"]] for r in plan["risks"]], [24, 46, 90, 18])]
    E += [Spacer(0, 6), Paragraph("七、无障碍安排", H2)] + [Paragraph("· " + x, B) for x in plan["accessibility"]]
    E += [Spacer(0, 6), Paragraph("八、报名信息保护", H2)] + [Paragraph("· " + x, B) for x in plan["privacy"]]
    if plan["sources"]:
        E += [Spacer(0, 6), Paragraph("出处", H2)] + [Paragraph(f"[{s['id']}] {s['publisher']}：《{s['title']}》（{s['date']}）{s['url']}", S) for s in plan["sources"]]
    doc.build(E)
    aigc.write_pdf_metadata(out, _record("plan", p["title"]))
    return str(out)


def budget_xlsx(plan: dict, out: Path):
    """预算表 Excel：小计和合计用公式，打开即可改单价 / 数量自动重算。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    b = plan["budget"]
    wb = Workbook()
    ws = wb.active
    ws.title = "预算"
    ws.append([f"{plan['event']['title']} · 预算表（AI 生成，签约前以实际报价为准）"])
    ws.append(["类别", "项目", "单价（元）", "数量", "单位", "小计（元）"])
    for r in b["items"]:
        n = ws.max_row + 1
        ws.append([r["cat"], r["item"], r["unit_price"], r["qty"], r["unit"], f"=C{n}*D{n}"])
    last = ws.max_row
    ws.append(["", "小计", "", "", "", f"=SUM(F3:F{last})"])
    ws.append(["", "不可预见费（10%）", "", "", "", f"=ROUND(F{last + 1}*0.1,0)"])
    ws.append(["", "合计", "", "", "", f"=F{last + 1}+F{last + 2}"])
    ws.append(["", "人均", "", "", "", f"=ROUND(F{last + 3}/{plan['event']['capacity']},2)"])
    ws["A1"].font = Font(bold=True, size=13)
    for c in ws[2]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="F3EBDD")
    for row in ws.iter_rows(min_row=last + 1, max_row=last + 4):
        row[1].font = Font(bold=True)
    for col, w in zip("ABCDEF", (8, 46, 12, 8, 6, 12)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=3):
        row[1].alignment = Alignment(wrap_text=True)
    wb.properties.creator = PRODUCER
    wb.properties.keywords = "AIGC; AI生成合成内容; GB 45438-2025"
    wb.save(out)
    return str(out)
