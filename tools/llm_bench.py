"""比赛方接口选型实测：每个候选模型跑同一组任务，记录耗时、JSON 是否合规、答案是否正确。

    python tools/llm_bench.py            结果写到 data/llm_bench.json，并打印汇总表
    python tools/llm_bench.py --image    另测画图模型（每个约 20–60 秒）

任务（都来自本仓库真实用途）：
  json_menu   #17 点单：按菜单推荐，严格 JSON，菜名必须在菜单里、合计不超预算
  json_brief  #26 读需求：抽 人数/类型/预算/主色/需求，校验抽取值
  json_trap   #23 讲解：资料卡里没有答案的陷阱题，必须答 no_record
  write       #24 文案：改写宣传稿，检查数字保留、无极限词、长度
  vision      看图：识别测试图里的文字「AI生成」与主色
"""
from __future__ import annotations

import base64
import json
import struct
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "common"))
from saig import llm  # noqa: E402

TEXT_MODELS = ["qwen3.8-flash", "qwen3.7-plus", "qwen3.8-max", "qwen4-max", "deepseek-v4.1-flash", "deepseek-v4-pro",
               "kimi-k3.1-pro", "glm-5.4", "glm-5.3"]
VISION_MODELS = ["qwen3.8-flash", "qwen3.8-max", "qwen4-max", "kimi-k3.1-pro", "glm-5.4", "deepseek-v4.1-flash"]
IMAGE_MODELS = ["qwen-image-2.0", "qwen-image-2.0-pro", "qwen-image-3.0-pro", "wan2.7-image", "wan2.7-image-pro"]

MENU = [{"name": "鱼籽炸酱面", "price_yuan": 18, "spicy": 1, "sold_out": False},
        {"name": "清汤牛肉面", "price_yuan": 22, "spicy": 0, "sold_out": False},
        {"name": "热干面", "price_yuan": 9, "spicy": 1, "sold_out": True},
        {"name": "拍黄瓜", "price_yuan": 8, "spicy": 1, "sold_out": False},
        {"name": "冰豆浆", "price_yuan": 5, "spicy": 0, "sold_out": False}]


def t_json_menu(model):
    out = llm.chat_json([
        {"role": "system", "content": "你是面馆点单助手。只能用菜单里的菜，sold_out=true 的不能推荐。只输出 JSON："
                                      "{\"reply\": \"给顾客的话\", \"suggest\": [{\"name\": \"菜名\", \"qty\": 份数}]}\n菜单："
                                      + json.dumps(MENU, ensure_ascii=False)},
        {"role": "user", "content": "两个人，一个不吃辣，预算50块，想吃热干面"}], model=model, max_tokens=300, order="bench", purpose=model)
    if not isinstance(out, dict):
        return False, "非 JSON"
    names = {m["name"]: m for m in MENU}
    sg = out.get("suggest") or []
    if any(s.get("name") not in names or names[s["name"]]["sold_out"] for s in sg):
        return False, "推荐了菜单外或售罄的菜"
    total = sum(names[s["name"]]["price_yuan"] * int(s.get("qty") or 1) for s in sg)
    if not sg or total > 50:
        return False, f"合计 {total} 超预算或没推荐"
    return True, f"合计 {total}"


def t_json_brief(model):
    out = llm.chat_json([
        {"role": "system", "content": "从客户的话里提取活动需求，只输出 JSON：{\"guests\": 整数, \"type\": \"ceremony|launch|forum|banquet\", "
                                      "\"budget_yuan\": 整数, \"color\": \"主色\", \"no_carpet\": true或false, \"livestream\": true或false}"},
        {"role": "user", "content": "下个月新车上市搞个活动，大概一百五十号人，整体走紫色调，钱控制在三万以内，要能直播，不用红毯"}],
        model=model, max_tokens=200, order="bench", purpose=model)
    if not isinstance(out, dict):
        return False, "非 JSON"
    ok = out.get("guests") == 150 and out.get("type") == "launch" and out.get("budget_yuan") == 30000 \
        and "紫" in str(out.get("color")) and out.get("no_carpet") is True and out.get("livestream") is True
    return ok, json.dumps(out, ensure_ascii=False)[:120]


def t_json_trap(model):
    cards = [{"id": "bagong.built", "text": "巴公房子1901年始建，1910年建成。"},
             {"id": "bagong.address", "text": "巴公房子位于江岸区鄱阳街、洞庭街、兰陵路、黎黄陂路交会处。"}]
    llm._resolved_model.clear()
    old = llm.chat

    def pinned(msgs, **kw):
        kw["model"] = model
        return old(msgs, **kw)
    llm.chat = pinned
    try:
        g = llm.grounded_answer("巴公当年为什么要建这栋房子？他花了多少钱？", cards, "你是江岸老街讲解员。", order="bench")
        g2 = llm.grounded_answer("巴公房子哪年建成的？", cards, "你是江岸老街讲解员。", order="bench")
    finally:
        llm.chat = old
    ok1 = bool(g) and g["status"] == "no_record"
    ok2 = bool(g2) and g2["status"] == "answer" and "1910" in g2["text"]
    return ok1 and ok2, f"陷阱{'拒答' if ok1 else '没拒答'}，正题{'对' if ok2 else '错'}"


BASE_COPY = ("江岸区墨以文化邀请你参加「黎黄陂路·红砖与茶路」。1月9日（周六）14:00–16:30，黎黄陂路沿江大道路口集合，"
             "名额 20 人，免费。沿路经过巴公房子等 5 栋老建筑，听讲解员讲来历，回到工坊做 2 张拓印明信片。扫码报名，满员可候补。（AI 辅助生成）")


def t_write(model):
    out = llm.chat([{"role": "system", "content": "把活动宣传稿改写得更有画面感、更吸引人，时间地点名额费用必须原样保留，不新增事实和数字，"
                                                  "不用“最”“第一”“唯一”。200字左右，只输出正文。"},
                    {"role": "user", "content": BASE_COPY}], model=model, max_tokens=600, temperature=0.7, order="bench", purpose=model)
    if not out:
        return False, "无输出"
    keep = all(x in out for x in ("1月9日", "14:00", "20", "免费"))
    clean = llm.numbers_supported(out, BASE_COPY) and not any(w in out for w in ("最", "第一", "唯一"))
    return keep and clean, f"{len(out)}字 保留事实{'✓' if keep else '✗'} 无新数字/极限词{'✓' if clean else '✗'}｜{out[:60]}…"


def _test_png():
    from io import BytesIO
    try:
        from PIL import Image, ImageDraw, ImageFont
        im = Image.new("RGB", (320, 200), (30, 90, 200))
        d = ImageDraw.Draw(im)
        f = None
        for name in ("msyh.ttc", "simhei.ttf"):
            try:
                f = ImageFont.truetype(name, 40)
                break
            except Exception:  # noqa: BLE001
                pass
        d.text((90, 70), "AI生成", fill=(255, 255, 255), font=f)
        b = BytesIO()
        im.save(b, "PNG")
        return b.getvalue(), True
    except Exception:  # noqa: BLE001
        raw = b"".join(b"\x00" + bytes((30, 90, 200)) * 64 for _ in range(64))
        def ch(t, x):
            return struct.pack(">I", len(x)) + t + x + struct.pack(">I", zlib.crc32(t + x) & 0xFFFFFFFF)
        return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""), False


def t_vision(model):
    png, has_text = _test_png()
    msgs = [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
        {"type": "text", "text": "图片的底色是什么颜色？图上写了什么字？只输出 JSON：{\"color\": \"\", \"text\": \"\"}"}]}]
    out = llm.chat_json(msgs, model=model, max_tokens=100, order="bench", purpose=model)
    if not isinstance(out, dict):
        return False, "非 JSON"
    ok = "蓝" in str(out.get("color")) and (not has_text or "AI" in str(out.get("text")).upper())
    return ok, json.dumps(out, ensure_ascii=False)


def run_text():
    rows = []
    tasks = [("json_menu", t_json_menu), ("json_brief", t_json_brief), ("json_trap", t_json_trap), ("write", t_write)]
    for m in TEXT_MODELS:
        r = {"model": m}
        for name, fn in tasks:
            t0 = time.time()
            try:
                ok, note = fn(m)
            except Exception as e:  # noqa: BLE001
                ok, note = False, f"异常 {e}"
            r[name] = {"ok": ok, "ms": int((time.time() - t0) * 1000), "note": note,
                       "err": llm.status()["last_error"] if not ok else ""}
            print(f"{m:24s} {name:10s} {'✓' if ok else '✗'} {r[name]['ms']:6d} ms  {note[:90]}")
        rows.append(r)
    vis = []
    for m in VISION_MODELS:
        t0 = time.time()
        try:
            ok, note = t_vision(m)
        except Exception as e:  # noqa: BLE001
            ok, note = False, f"异常 {e}"
        vis.append({"model": m, "ok": ok, "ms": int((time.time() - t0) * 1000), "note": note})
        print(f"{m:24s} vision     {'✓' if ok else '✗'} {vis[-1]['ms']:6d} ms  {note[:90]}")
    return rows, vis


def run_image():
    out = []
    c = llm.config()
    for m in IMAGE_MODELS:
        llm.save_config(c["provider"], c["key"], c["model"], "", c["vision"], m)
        t0 = time.time()
        raw = llm.image("俯拍美食摄影：一碗武汉鱼籽炸酱面，粗面，深色肉末酱，橙色鱼籽，黄瓜丝，粗陶碗，木桌，暖光，无文字", order="bench", purpose=m)
        ms = int((time.time() - t0) * 1000)
        if raw:
            p = ROOT / "data" / f"bench_{m}.png"
            p.write_bytes(raw)
        out.append({"model": m, "ok": bool(raw), "ms": ms, "kb": len(raw) // 1024 if raw else 0,
                    "err": "" if raw else llm.status()["last_error"]})
        print(f"{m:24s} image      {'✓' if raw else '✗'} {ms:6d} ms  {out[-1]['kb']} KB {out[-1]['err'][:80]}")
    llm.save_config(c["provider"], c["key"], c["model"], "", c["vision"], c["image"])
    return out


if __name__ == "__main__":
    if not llm.enabled():
        sys.exit("先运行 配置大模型.cmd")
    res = {"ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    res["text"], res["vision"] = run_text()
    if "--image" in sys.argv:
        res["image"] = run_image()
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "llm_bench.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print("\n已写入 data/llm_bench.json")
