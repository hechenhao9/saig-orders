"""#30 OPC 市集摊主一句话开店 —— 本地服务（http://127.0.0.1:8030/）。

摊主说三句话 → 解析 → 确认 → 一键上线店铺页 + 店铺小助手 + 二维码海报 + 可导出静态网页。
"""
from __future__ import annotations

import io
import json
import os
import socket
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

import segno  # noqa: E402
from fastapi import HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, Response  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from saig import llm  # noqa: E402
from saig.server import make_app, run  # noqa: E402

import engine  # noqa: E402
import store  # noqa: E402

STATIC = HERE / "frontend"
SAMPLES = json.loads((HERE / "samples" / "shops.json").read_text("utf-8"))

app = make_app(HERE, "#30 一句话开店")


# ---------------------------------------------------------------- helpers
def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def base_url(request: Request | None) -> str:
    if os.environ.get("SAIG_PUBLIC_BASE"):
        return os.environ["SAIG_PUBLIC_BASE"].rstrip("/")
    host = request.headers.get("host", "127.0.0.1:8030") if request else "127.0.0.1:8030"
    name, _, port = host.partition(":")
    if name in ("127.0.0.1", "localhost") and os.environ.get("SAIG_HOST") == "0.0.0.0":
        name = lan_ip()
    return f"http://{name}{':' + port if port else ''}"


def shop_url(request: Request | None, sid: str) -> str:
    return f"{base_url(request)}/s/{sid}"


def need_shop(sid: str) -> dict:
    s = store.get_shop(sid)
    if not s:
        raise HTTPException(404, "没有这个店铺")
    return s


def build_shop(sentences: list[str], sid: str | None = None) -> dict:
    """完整流水线：三句话 → 解析 → 过滤 → 店铺数据（不改动、不润色）。"""
    draft = engine.parse(sentences)
    shop, extra = engine.finalize(draft)
    shop["ad_catches"] = draft["ad_catches"] + extra
    shop["id"] = sid or store.slugify(shop.get("wechat") or "shop")
    return shop


def seed_samples(force: bool = False) -> list[dict]:
    out = []
    for s in SAMPLES:
        if not force and store.get_shop(s["id"]):
            continue
        t0 = time.perf_counter()
        shop = build_shop(s["sentences"], s["id"])
        shop["owner_note"] = s.get("owner_note", "")
        out.append(store.save_shop(shop, build_seconds=round(time.perf_counter() - t0, 3), sample=True))
    return out


seed_samples()


# ---------------------------------------------------------------- 店主端
@app.get("/api/status")
def status():
    return {"llm": llm.status(), "shops": len(store.list_shops()), "lan": base_url(None)}


@app.get("/api/eval")
def eval_summary():
    p = HERE / "eval_results.json"
    if not p.exists():
        return {}
    r = json.loads(p.read_text("utf-8"))
    return {k: v for k, v in r.items() if k not in ("qa", "parse")}


@app.get("/api/samples")
def samples():
    return SAMPLES


@app.post("/api/samples/rebuild")
def samples_rebuild():
    """用真实流水线重新生成 5 个样例店铺（评委可复现）。"""
    shops = seed_samples(force=True)
    return [{"id": s["id"], "name": s["name"], "products": len(s["products"]), "catches": len(s["ad_catches"])} for s in shops]


@app.post("/api/parse")
def parse(body: dict):
    sentences = body.get("sentences") or []
    if isinstance(sentences, str):
        sentences = [sentences]
    t0 = time.perf_counter()
    ss = [str(x)[:400] for x in sentences][:6]
    d = engine.parse(ss)
    if body.get("ai", True):
        d = ai_parse(ss, d)
    d["parse_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return d


@app.post("/api/check")
def check(body: dict):
    return {"hits": engine.ad_check(str(body.get("text", ""))[:2000])}


@app.post("/api/shops")
def create_shop(body: dict, request: Request):
    draft = body.get("draft") or {}
    if not draft.get("products"):
        raise HTTPException(400, "至少要有一样商品和价格")
    shop, catches = engine.finalize(draft)
    shop["ad_catches"] = (draft.get("ad_catches") or []) + catches
    shop["id"] = store.slugify(shop.get("wechat") or "shop")
    sec = body.get("build_seconds")
    saved = store.save_shop(shop, build_seconds=float(sec) if sec is not None else None)
    return {"id": saved["id"], "url": shop_url(request, saved["id"]), "shop": saved, "catches": catches}


@app.get("/api/shops")
def shops(request: Request):
    out = store.list_shops()
    for s in out:
        s["url"] = shop_url(request, s["id"])
    return out


@app.get("/api/shops/{sid}")
def shop_get(sid: str, request: Request):
    s = need_shop(sid)
    s["url"] = shop_url(request, sid)
    return s


@app.put("/api/shops/{sid}")
def shop_put(sid: str, body: dict):
    old = need_shop(sid)
    merged = {**old, **body}
    shop, catches = engine.finalize(merged)
    seen = {c["sentence"] for c in old.get("ad_catches") or []}
    shop["ad_catches"] = (old.get("ad_catches") or []) + [c for c in catches if c["sentence"] not in seen]
    shop["id"] = sid
    for k in ("views", "build_seconds", "created", "published", "sample", "url", "questions", "unknown_questions",
              "messages", "open_messages"):
        shop.pop(k, None)
    return {"shop": store.save_shop(shop), "catches": catches}


@app.delete("/api/shops/{sid}")
def shop_delete(sid: str):
    need_shop(sid)
    store.delete_shop(sid)
    return {"ok": True}


@app.get("/api/inbox")
def inbox(shop: str | None = None):
    return store.inbox(shop)


@app.post("/api/inbox/{mid}/done")
def inbox_done(mid: int):
    store.mark_done(mid)
    return {"ok": True}


# ---------------------------------------------------------------- 顾客端
@app.get("/s/{sid}")
def shop_page(sid: str):
    need_shop(sid)
    return FileResponse(STATIC / "shop.html")


@app.get("/api/public/{sid}")
def public(sid: str, request: Request):
    s = engine.public_view(need_shop(sid))
    s["url"] = shop_url(request, sid)
    s["llm"] = llm.status()
    return s


@app.post("/api/public/{sid}/view")
def view(sid: str):
    need_shop(sid)
    return {"views": store.add_view(sid)}


def _shop_cards(shop: dict) -> list[dict]:
    pv = engine.public_view(shop)
    cards = [{"id": "products", "text": "商品价目：" + "；".join(
        f"{p['name']} {engine.fmt_price(p)}" + (f"（{p['desc']}）" if p.get("desc") else "") for p in pv.get("products") or [])}]
    pay = "、".join(k for k, v in (pv.get("payment") or {}).items() if v)
    for k, label, val in (("name", "店名", pv.get("name")), ("location", "出摊地点", pv.get("location")),
                          ("days", "出摊时间", f"{pv.get('days_text', '')} {pv.get('time_start', '')}–{pv.get('time_end', '')} {pv.get('time_note', '')}"),
                          ("payment", "付款方式", pay), ("delivery", "外送说明", pv.get("delivery_note")),
                          ("reservation", "预订说明", pv.get("reservation_note")), ("promo", "优惠说明", pv.get("promo")),
                          ("wechat", "联系方式", " ".join(x for x in (pv.get("wechat"), pv.get("phone")) if x))):
        if val and str(val).strip(" –"):
            cards.append({"id": k, "text": f"{label}：{val}"})
    for n, f in enumerate(pv.get("facts") or []):
        cards.append({"id": f"facts{n}", "text": f"店主原话：{f}"})
    return cards


def polish(shop: dict, q: str, a: dict, history=None) -> dict:
    """店铺小助手（大模型）：只依据这家店的资料卡回答；数字必须出自资料卡，夸大用语拦下；无依据就请顾客留言。"""
    if not llm.enabled():
        return {**a, "by": "rule"}
    g = llm.grounded_answer(q, _shop_cards(shop), f"你是市集小摊「{shop.get('name', '')}」的店铺小助手，替摊主回答顾客，亲切简短。",
                            order="30", history=history, max_chars=100,
                            extra_rules="不得承诺资料里没有的优惠、功效、产地或保质期；不用“最”“第一”等极限词。")
    if not g or engine.ad_check(g["text"]):
        return {**a, "by": "rule"}
    if g["status"] == "no_record":
        return {**a, "answer": engine.UNKNOWN, "unknown": True, "grounded": [], "by": "llm", "model": g["model"]}
    grounded = list(dict.fromkeys("facts" if i.startswith("facts") else i for i in g["ids"]))
    return {**a, "answer": g["text"], "unknown": False, "grounded": grounded, "polished": True,
            "original": a["answer"], "by": "llm", "model": g["model"]}


def ai_parse(sentences: list[str], d: dict) -> dict:
    """大模型补全「一句话开店」：补出规则漏掉的商品（价格必须在原话里），并按原话写商品介绍。"""
    if not llm.enabled():
        return d
    text = "。".join(sentences)
    data = llm.chat_json([
        {"role": "system", "content": "你帮市集摊主把口述整理成店铺商品卡。只用原话信息，不加形容词和功效，不用“最”。"
                                      "输出 JSON：{\"products\": [{\"name\": \"商品名\", \"price\": 数字, \"unit\": \"杯/份/个…\", "
                                      "\"desc\": \"20字以内介绍，只用原话里关于这件商品的信息；原话没提就写空字符串\"}]}"},
        {"role": "user", "content": text}], temperature=0.2, max_tokens=700, order="30", purpose="开店解析")
    if not isinstance(data, dict) or not isinstance(data.get("products"), list):
        return d
    have = {p["name"]: p for p in d.get("products") or []}
    nums = set(__import__("re").findall(r"\d+(?:\.\d+)?", engine.normalize(text)))
    added = 0
    for x in data["products"][:30]:
        if not isinstance(x, dict) or not str(x.get("name", "")).strip():
            continue
        name = str(x["name"]).strip()[:16]
        desc = str(x.get("desc") or "").strip()[:40]
        p = have.get(name)
        if p is None:
            try:
                price = float(x.get("price"))
            except (TypeError, ValueError):
                continue
            pv = int(price) if price % 1 == 0 else price
            if str(pv) not in nums or name not in text:
                continue
            p = {"name": name, "price": pv, "price_max": None, "unit": str(x.get("unit") or "份")[:4], "note": "",
                 "free_of": [], "contains": [], "options": [], "facts": [], "icon": engine.icon_for(name), "desc": ""}
            d.setdefault("products", []).append(p)
            have[name] = p
            added += 1
        if desc and not engine.ad_check(desc) and llm.numbers_supported(desc, text):
            p["desc"], p["desc_custom"], p["desc_ai"] = desc, True, True
    d["ai"] = {"model": llm.status()["model"], "added": added}
    d["missing"] = engine.missing_fields(d)
    return d


@app.post("/api/public/{sid}/ask")
def ask(sid: str, body: dict):
    shop = need_shop(sid)
    q = str(body.get("q", "")).strip()[:200]
    if not q:
        raise HTTPException(400, "请输入问题")
    h = body.get("history") if isinstance(body.get("history"), list) else None
    shown = polish(shop, q, engine.answer(shop, q), h)
    # 入库的是顾客实际看到的那条回答：大模型改写了，或判为“资料里没有”，答案和 unknown 标记都跟着记；
    # 大模型没开、超时或被校验拦下时 polish 退回规则答案，记下的也就是规则答案。
    # 店主后台的“顾客问了但答不上来”名单按 unknown 统计，所以这里必须和页面一致。
    store.log_question(sid, q, shown)
    return shown


@app.post("/api/public/{sid}/message")
def message(sid: str, body: dict):
    need_shop(sid)
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "留言不能为空")
    mid = store.add_message(sid, str(body.get("name", "顾客")) or "顾客", str(body.get("contact", "")), text,
                            str(body.get("question", "")))
    return {"ok": True, "id": mid}


# ---------------------------------------------------------------- 分享：二维码、海报、导出
@app.get("/api/shops/{sid}/qr.svg")
def qr_svg(sid: str, request: Request):
    need_shop(sid)
    q = segno.make(shop_url(request, sid), error="m")
    buf = io.BytesIO()
    q.save(buf, kind="svg", scale=8, border=2, dark="#1f2430")
    return Response(buf.getvalue(), media_type="image/svg+xml")


@app.get("/api/shops/{sid}/qr.png")
def qr_png(sid: str, request: Request):
    need_shop(sid)
    buf = io.BytesIO()
    segno.make(shop_url(request, sid), error="m").save(buf, kind="png", scale=12, border=2)
    return Response(buf.getvalue(), media_type="image/png")


THEMES = {  # 背景, 主色, 深色
    "coffee": ("#f6efe6", "#8a5a3b", "#3e2a1f"), "tea": ("#eef6ec", "#4f8a5b", "#24412b"),
    "bakery": ("#fbf1e6", "#c27a3a", "#4a2e17"), "food": ("#fdf0ea", "#c4472d", "#4a1d12"),
    "jewelry": ("#eef2f5", "#4c6a7d", "#1e2c36"), "plant": ("#eef5ea", "#4d8a3c", "#20391a"),
    "craft": ("#eff0f8", "#4b55a0", "#1f2350"), "other": ("#f7efe9", "#a65a3a", "#3b2016"),
}


def font(size: int, bold: bool = False):
    cands = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
             "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
             "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc"]
    for c in cands:
        if Path(c).exists():
            try:
                return ImageFont.truetype(c, size)
            except OSError:
                continue
    return ImageFont.load_default()


def poster_png(shop: dict, url: str) -> bytes:
    bg, main, dark = THEMES.get(shop.get("category"), THEMES["other"])
    W, H = 1080, 1560
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    # 顶部：老街区拱窗剪影
    d.rectangle([0, 0, W, 430], fill=main)
    for i in range(7):
        x = 40 + i * 150
        d.rounded_rectangle([x, 250, x + 100, 430], radius=50, fill=dark)
        d.rectangle([x, 330, x + 100, 430], fill=dark)
    d.rectangle([0, 410, W, 430], fill=dark)

    def center(text, y, f, fill):
        w = d.textlength(text, font=f)
        d.text(((W - w) / 2, y), text, font=f, fill=fill)
    center("黎黄陂路市集", 60, font(40), "#ffffffcc")
    name = shop["name"]
    fs = 96 if len(name) <= 7 else 76 if len(name) <= 10 else 60
    center(name, 120, font(fs, True), "#ffffff")
    # 二维码卡片
    d.rounded_rectangle([190, 480, 890, 1180], radius=36, fill="#ffffff")
    qr = segno.make(url, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=20, border=1, dark=dark)
    q = Image.open(buf).convert("RGB").resize((620, 620), Image.NEAREST)
    im.paste(q, (230, 520))
    center("扫码看商品 · 问店铺小助手", 1210, font(46, True), dark)
    t = (shop.get("days_text") or "") + (f" {shop['time_start']}–{shop['time_end']}" if shop.get("time_start") else "")
    if t.strip():
        center("出摊时间：" + t.strip(), 1290, font(38), dark)
    if shop.get("location"):
        loc = shop["location"]
        center("地点：" + (loc if len(loc) <= 20 else loc[:20] + "…"), 1345, font(38), dark)
    center(url, 1420, font(28), "#555555")
    center("虚构示例店铺 · 页面由摊主三句话自动生成", 1475, font(26), "#777777")
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


@app.get("/api/shops/{sid}/poster.png")
def poster(sid: str, request: Request, download: int = 0):
    s = need_shop(sid)
    headers = {"Content-Disposition": f"attachment; filename=poster-{sid}.png"} if download else {}
    return Response(poster_png(s, shop_url(request, sid)), media_type="image/png", headers=headers)


def export_html(shop: dict, url: str) -> str:
    """单文件静态网页：样式、脚本、店铺数据、二维码全部内嵌，小助手在浏览器里离线运行。"""
    pub = engine.public_view(shop)
    for k in ("views", "build_seconds", "created", "published", "sample"):
        pub.pop(k, None)
    pub["url"] = url
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6, border=2, dark="#1f2430", xmldecl=False, svgns=True)
    html = (STATIC / "shop.html").read_text("utf-8")
    css = (STATIC / "shop.css").read_text("utf-8")
    data = json.dumps(pub, ensure_ascii=False).replace("</", "<\\/")
    qr = buf.getvalue().decode("utf-8")
    scripts = "".join(f"<script>{(STATIC / n).read_text('utf-8')}</script>" for n in ("agent.js", "art.js", "shop.js"))
    html = html.replace('<link rel="stylesheet" href="/static/shop.css">', f"<style>{css}</style>")
    html = html.replace("<!--SCRIPTS-->", f"<script>window.STATIC_SHOP={data};window.STATIC_QR={json.dumps(qr)};</script>{scripts}")
    import re
    html = re.sub(r'<script src="/static/[^"]+"></script>', "", html)
    return html


@app.get("/api/shops/{sid}/export.html")
def export_one(sid: str, request: Request):
    s = need_shop(sid)
    return HTMLResponse(export_html(s, shop_url(request, sid)),
                        headers={"Content-Disposition": f"attachment; filename=shop-{sid}.html"})


@app.get("/api/shops/{sid}/export.zip")
def export_zip(sid: str, request: Request, base: str = ""):
    s = need_shop(sid)
    url = base.rstrip("/") + "/" if base.startswith("https://") else shop_url(request, sid)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", export_html(s, url))
        z.writestr("poster.png", poster_png(s, url))
        z.writestr("使用说明.txt", "把 index.html 上传到任意静态网站（如 GitHub Pages、Gitee Pages、对象存储）即可访问。\n"
                   "店铺小助手在浏览器里离线运行，回答只来自店铺数据；顾客留言请加店主微信。\n"
                   f"二维码指向：{url}\n如果上传后的网址不同，请在开店工具里填写新网址后重新导出，二维码会跟着改。\n")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename=shop-{sid}.zip"})


if __name__ == "__main__":
    run(app, 8030)
