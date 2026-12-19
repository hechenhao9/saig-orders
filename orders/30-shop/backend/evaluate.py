"""#30 评测：店铺小助手问答准确率 + 三句话解析准确率 + 开店流水线耗时。

    python orders/30-shop/backend/evaluate.py      → 写 orders/30-shop/eval_results.json

问答：5 个样例店铺共 60 个顾客问题，每题写明答案里必须出现的事实（价格、时间、地点…）；
其中「店主没提供」的问题要求回答含“没有提供”，且不得出现编造内容（must_not）。
解析：5 个样例 + 10 种不同说法，逐字段核对（店名、商品数、价格、地点、时间、微信、付款、外送、预订、拦截词）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import engine  # noqa: E402

SAMPLES = json.loads((HERE / "samples" / "shops.json").read_text("utf-8"))
NO = "没有提供"

# (店铺, 问题, 必须包含, 不得包含)
QA = [
    # 巷口手冲
    ("xiangkou-coffee", "冷萃多少钱", ["22"], []),
    ("xiangkou-coffee", "手冲咖啡怎么卖", ["18", "杯"], []),
    ("xiangkou-coffee", "最便宜的是哪个", ["手工曲奇", "8"], []),
    ("xiangkou-coffee", "有没有不含奶的", ["燕麦拿铁"], ["冷萃（"]),
    ("xiangkou-coffee", "几点出摊", ["14:00", "21:00", "周五至周日"], []),
    ("xiangkou-coffee", "周一出摊吗", ["不出摊"], []),
    ("xiangkou-coffee", "摊位在哪", ["街头博物馆"], []),
    ("xiangkou-coffee", "能微信付吗", ["可以微信"], []),
    ("xiangkou-coffee", "能用现金吗", ["没有说", "现金"], ["可以现金"]),
    ("xiangkou-coffee", "能送外卖吗", ["不送"], []),
    ("xiangkou-coffee", "能预订吗", [NO], ["可以预订"]),
    ("xiangkou-coffee", "豆子是哪里的", ["云南保山"], []),
    ("xiangkou-coffee", "曲奇里有鸡蛋吗", ["含鸡蛋"], []),
    ("xiangkou-coffee", "有停车位吗", [NO], []),
    ("xiangkou-coffee", "手冲咖啡含糖吗", [NO], ["不含糖", "无糖"]),
    ("xiangkou-coffee", "卖不卖奶茶", ["没有「奶茶」"], []),
    ("xiangkou-coffee", "20元以内有什么", ["手冲咖啡", "手工曲奇"], ["冷萃 22"]),
    ("xiangkou-coffee", "店主微信多少", ["xiangkou_coffee"], []),
    # 阿苗手作银饰
    ("amiao-silver", "戒指多少钱", ["128"], []),
    ("amiao-silver", "耳钉和手链哪个便宜", ["银耳钉", "68"], []),
    ("amiao-silver", "是什么银", ["S925"], []),
    ("amiao-silver", "收现金吗", ["不支持现金"], []),
    ("amiao-silver", "可以定制吗", ["可以", "定制"], []),
    ("amiao-silver", "周日几点收摊", ["18:00"], []),
    ("amiao-silver", "能刻英文吗", ["中英文"], []),
    ("amiao-silver", "会褪色吗", [NO], ["不褪色", "永不"]),
    ("amiao-silver", "能邮寄吗", [NO], ["可以邮寄"]),
    ("amiao-silver", "刻字多少钱", ["20"], []),
    ("amiao-silver", "周三出摊吗", ["不出摊"], []),
    ("amiao-silver", "戴着能治失眠吗", [NO], ["治疗失眠"]),
    # 陂路早点
    ("bolu-zaodian", "热干面能做不辣的吗", ["不辣"], []),
    ("bolu-zaodian", "欢喜坨怎么卖", ["5", "3个"], []),
    ("bolu-zaodian", "蛋酒里有什么", ["鸡蛋", "米酒"], []),
    ("bolu-zaodian", "豆皮含不含肉", [NO], []),
    ("bolu-zaodian", "几点开门", ["06:30"], []),
    ("bolu-zaodian", "周二早上出摊吗", ["周二出摊"], []),
    ("bolu-zaodian", "能送吗", ["可以送", "1公里"], []),
    ("bolu-zaodian", "收现金吗", ["可以现金"], []),
    ("bolu-zaodian", "做了多少年", ["二十年"], []),
    ("bolu-zaodian", "最贵的是哪个", ["豆皮", "10"], []),
    ("bolu-zaodian", "有优惠吗", [NO], ["打折"]),
    ("bolu-zaodian", "欢喜坨是什么做的", ["糯米"], []),
    # 小满多肉
    ("xiaoman-duorou", "招牌是什么", ["多肉拼盘", "45"], []),
    ("xiaoman-duorou", "配送要钱吗", ["满100元免配送费"], []),
    ("xiaoman-duorou", "下雨天出摊吗", ["下雨天不出摊"], []),
    ("xiaoman-duorou", "仙人掌多少钱", ["12"], []),
    ("xiaoman-duorou", "能防辐射吗", [NO], ["能防辐射"]),
    ("xiaoman-duorou", "有没有绿萝", ["没有「绿萝」"], []),
    ("xiaoman-duorou", "陶盆多少钱", ["30"], []),
    ("xiaoman-duorou", "有什么优惠", ["满100元"], []),
    ("xiaoman-duorou", "能用支付宝吗", ["可以支付宝"], []),
    ("xiaoman-duorou", "多肉是自己养的吗", ["自家阳台"], []),
    # 旧时光帆布
    ("jiushiguang-canvas", "衬衫多少钱", ["60–120"], []),
    ("jiushiguang-canvas", "能支付宝吗", ["不支持支付宝"], []),
    ("jiushiguang-canvas", "可以预订吗", ["不接受预订"], []),
    ("jiushiguang-canvas", "包能邮寄吗", ["不送"], []),
    ("jiushiguang-canvas", "有没有卫衣", ["没有「卫衣」"], []),
    ("jiushiguang-canvas", "能开发票吗", [NO], []),
    ("jiushiguang-canvas", "周末出摊吗", ["周末出摊"], []),
    ("jiushiguang-canvas", "钥匙扣多少钱", ["25"], []),
    ("jiushiguang-canvas", "衬衫洗过吗", ["洗过消毒过"], []),
    ("jiushiguang-canvas", "可以试穿吗", [NO], ["可以试穿"]),
    # 换一种问法（口语、错别字少量、组合问题）
    ("xiangkou-coffee", "老板，拿铁多少钱一杯", ["24"], []),
    ("xiangkou-coffee", "星期六你们开不开", ["周六出摊"], []),
    ("xiangkou-coffee", "可以扫支付宝吗", ["可以支付宝"], []),
    ("xiangkou-coffee", "我乳糖不耐受，能喝什么", ["燕麦拿铁"], []),
    ("xiangkou-coffee", "你们家的豆子是什么豆", ["云南保山"], []),
    ("xiangkou-coffee", "晚上几点收摊", ["21:00"], []),
    ("amiao-silver", "银戒指贵不贵", ["128"], []),
    ("amiao-silver", "你们摊子具体在什么位置", ["老洋房"], []),
    ("amiao-silver", "手链能刻字吗", ["刻字"], []),
    ("amiao-silver", "有没有项链", ["没有「项链」"], []),
    ("bolu-zaodian", "热干面辣不辣", ["不辣"], []),
    ("bolu-zaodian", "豆皮一份多少钱", ["10"], []),
    ("bolu-zaodian", "有没有面窝", ["没有「面窝」"], []),
    ("bolu-zaodian", "蛋酒有酒精吗", [], ["不含酒精", "没有酒精"]),
    ("xiaoman-duorou", "周五去能买到吗", ["周五不出摊"], []),
    ("xiaoman-duorou", "拼盘多少钱", ["45"], []),
    ("xiaoman-duorou", "养护卡片要钱吗", ["附送"], []),
    ("jiushiguang-canvas", "帆布包是手绘的吗", ["一笔一笔画"], []),
    ("jiushiguang-canvas", "可以用现金吗", ["不支持现金"], []),
    ("jiushiguang-canvas", "最便宜的东西多少钱", ["手绘钥匙扣", "25"], []),
]

# 解析：5 个样例 + 10 种不同说法  (三句话, 期望字段)
PARSE = [(s["sentences"], exp) for s, exp in zip(SAMPLES, [
    {"name": "巷口手冲", "n": 4, "prices": {"手冲咖啡": 18, "冷萃": 22, "燕麦拿铁": 24, "手工曲奇": 8}, "loc": "街头博物馆",
     "days": [5, 6, 7], "time": ("14:00", "21:00"), "wechat": "xiangkou_coffee", "pay": {"微信": True, "支付宝": True},
     "delivery": False, "catch": ["最好喝", "纯天然"]},
    {"name": "阿苗手作银饰", "n": 4, "prices": {"手打银戒指": 128, "银耳钉": 68, "刻字手链": 158}, "loc": "老洋房",
     "days": [6, 7], "time": ("10:00", "18:00"), "wechat": "amiao_silver", "pay": {"现金": False}, "reservation": True,
     "catch": ["治疗", "保证"]},
    {"name": "陂路早点", "n": 4, "prices": {"热干面": 8, "欢喜坨": 5, "蛋酒": 6, "豆皮": 10}, "loc": "巷子口",
     "days": [1, 2, 3, 4, 5, 6, 7], "time": ("06:30", "11:00"), "wechat": "bolu_zaodian", "pay": {"现金": True},
     "delivery": True, "catch": ["第一"]},
    {"name": "小满多肉", "n": 4, "prices": {"小盆多肉": 15, "多肉拼盘": 45, "手绘陶盆": 30, "桌面仙人掌": 12}, "loc": "拐角",
     "days": [6, 7], "time": ("15:00", "20:00"), "wechat": "xiaoman_duorou", "delivery": True, "catch": ["防辐射"]},
    {"name": "旧时光帆布", "n": 3, "prices": {"手绘帆布包": 88, "古着衬衫": 60, "手绘钥匙扣": 25}, "loc": "空地",
     "days": [5, 6, 7], "time": ("13:00", "22:00"), "wechat": "jiushiguang_bag", "pay": {"微信": True, "支付宝": False},
     "reservation": False, "catch": ["顶级", "绝对"]},
])] + [
    (["我在黎黄陂路卖柠檬茶，店名叫「酸甜柠檬」，手打柠檬茶十五块一杯，百香果柠檬茶十八块钱一杯。",
      "周二到周五下午四点到晚上十点在黎黄陂路口的公交站旁边，扫码付款，微信 lemon_abc12。",
      "柠檬是自己挑的，柠檬茶可以做无糖的。"],
     {"name": "酸甜柠檬", "n": 2, "prices": {"手打柠檬茶": 15, "百香果柠檬茶": 18}, "loc": "公交站", "days": [2, 3, 4, 5],
      "time": ("16:00", "22:00"), "wechat": "lemon_abc12", "pay": {"微信": True}}),
    (["摊名叫小巷面包，碱水面包12元一个、肉松小贝6元一个、全麦吐司25元一条",
      "每周六上午9点到下午3点在黎黄陂路的市集帐篷区摆摊，只收微信，微信号 xiaoxiang_bread",
      "每天凌晨四点起来揉面，肉松小贝含鸡蛋和奶油"],
     {"name": "小巷面包", "n": 3, "prices": {"碱水面包": 12, "肉松小贝": 6, "全麦吐司": 25}, "loc": "帐篷区", "days": [6],
      "time": ("09:00", "15:00"), "wechat": "xiaoxiang_bread", "pay": {"微信": True, "现金": False}}),
    (["我做手工蜡烛，香薰蜡烛58元一个，蜡烛礼盒128元一盒",
      "周末下午两点半到晚上八点在黎黄陂路老邮局门口，微信支付宝现金都行，可以快递，微信 candle_home",
      "蜡烛用的是大豆蜡，顶级香料，能安神助眠"],
     {"n": 2, "prices": {"香薰蜡烛": 58, "蜡烛礼盒": 128}, "loc": "老邮局门口", "days": [6, 7], "time": ("14:30", "20:00"),
      "wechat": "candle_home", "delivery": True, "pay": {"现金": True}, "catch": ["顶级", "助眠"]}),
    (["热干面7块，面窝两块五一个，糊汤粉8块一碗",
      "每天早上6点到10点在黎黄陂路菜场门口，现金微信都收，不送外卖，微信 hu_noodle88",
      "老汉口口味，做了十几年"],
     {"n": 3, "prices": {"热干面": 7, "面窝": 2.5, "糊汤粉": 8}, "loc": "菜场门口", "days": [1, 2, 3, 4, 5, 6, 7],
      "time": ("06:00", "10:00"), "wechat": "hu_noodle88", "delivery": False}),
    (["我的摊叫小石头手绘，手绘明信片5元一张，帆布贴纸3元一张，定制头像画99元一幅",
      "周五晚上7点到10点在黎黄陂路街角，支持微信和支付宝，可以提前预约定制，微信号 stone_draw",
      "全部是我自己画的，全网独家设计"],
     {"name": "小石头手绘", "n": 3, "prices": {"手绘明信片": 5, "帆布贴纸": 3, "定制头像画": 99}, "loc": "街角", "days": [5],
      "time": ("19:00", "22:00"), "wechat": "stone_draw", "reservation": True, "catch": ["全网", "独家"]}),
    (["卖鲜花，单支玫瑰10元一支，小花束39元一束，向日葵15元一支",
      "周六周日上午10点到晚上6点，在黎黄陂路教堂对面的花坛边出摊，可以同城闪送，微信 flower_lhp",
      "花是每天早上从花卉市场进的"],
     {"n": 3, "prices": {"单支玫瑰": 10, "小花束": 39, "向日葵": 15}, "loc": "花坛边", "days": [6, 7], "time": ("10:00", "18:00"),
      "wechat": "flower_lhp", "delivery": True}),
    (["店名「阿伟烤肠」，脆皮烤肠5元一根，芝士烤肠8元一根，玉米3元一根",
      "除了周一每天下午5点到晚上11点在黎黄陂路夜市入口出摊，微信 awei_bbq，不接受预订",
      "肠是现烤的，芝士烤肠含奶酪"],
     {"name": "阿伟烤肠", "n": 3, "prices": {"脆皮烤肠": 5, "芝士烤肠": 8, "玉米": 3}, "loc": "夜市入口", "days": [2, 3, 4, 5, 6, 7],
      "time": ("17:00", "23:00"), "wechat": "awei_bbq", "reservation": False}),
    (["我卖二手书和老唱片，二手书10到30元一本，老唱片45元一张",
      "周日下午1点到6点在黎黄陂路书店门口摆摊，只收现金，微信 oldbook_wh",
      "书都是我自己收的，品相写在书签上"],
     {"n": 2, "prices": {"二手书": 10, "老唱片": 45}, "loc": "书店门口", "days": [7], "time": ("13:00", "18:00"),
      "wechat": "oldbook_wh", "pay": {"现金": True, "微信": False}}),
    (["手工皂25元一块，洗发皂30元一块，旅行装皂片15元一盒",
      "每周三和周六下午2点到7点，在黎黄陂路创意园门口，微信支付宝都可以，可以邮寄，包邮满99元，微信 soap_studio",
      "用的是橄榄油和椰子油，100%纯天然无添加，能治疗湿疹"],
     {"n": 3, "prices": {"手工皂": 25, "洗发皂": 30, "旅行装皂片": 15}, "loc": "创意园门口", "days": [3, 6], "time": ("14:00", "19:00"),
      "wechat": "soap_studio", "delivery": True, "catch": ["100%", "纯天然", "治疗"]}),
    (["酸梅汤6元一杯，绿豆汤5元一杯，冰粉8元一碗",
      "夏天每天中午12点到晚上8点在黎黄陂路的树荫下，扫码付款，下雨不出摊，微信 summer_drink",
      "酸梅汤是自己熬的，冰粉可以做不加糖的"],
     {"n": 3, "prices": {"酸梅汤": 6, "绿豆汤": 5, "冰粉": 8}, "loc": "树荫下", "days": [1, 2, 3, 4, 5, 6, 7],
      "time": ("12:00", "20:00"), "wechat": "summer_drink"}),
]


def check_parse(d: dict, exp: dict) -> list[str]:
    errs = []
    if "name" in exp and d["name"] != exp["name"]:
        errs.append(f"店名 {d['name']} != {exp['name']}")
    if len(d["products"]) != exp["n"]:
        errs.append(f"商品数 {len(d['products'])} != {exp['n']}：{[p['name'] for p in d['products']]}")
    got = {p["name"]: p["price"] for p in d["products"]}
    for k, v in exp["prices"].items():
        if got.get(k) != v:
            errs.append(f"价格 {k}: {got.get(k)} != {v}")
    if exp["loc"] not in d["location"]:
        errs.append(f"地点 {d['location']!r} 不含 {exp['loc']}")
    if d["days"] != exp["days"]:
        errs.append(f"出摊日 {d['days']} != {exp['days']}")
    if (d["time_start"], d["time_end"]) != exp["time"]:
        errs.append(f"时间 {(d['time_start'], d['time_end'])} != {exp['time']}")
    if d["wechat"] != exp["wechat"]:
        errs.append(f"微信 {d['wechat']} != {exp['wechat']}")
    for k, v in exp.get("pay", {}).items():
        if d["payment"].get(k) != v:
            errs.append(f"付款 {k}: {d['payment'].get(k)} != {v}")
    for k in ("delivery", "reservation"):
        if k in exp and d[k] != exp[k]:
            errs.append(f"{k}: {d[k]} != {exp[k]}")
    terms = " ".join(t for c in d["ad_catches"] for t in c["terms"])
    for t in exp.get("catch", []):
        if t not in terms:
            errs.append(f"没拦住 {t}")
    shown = d["story"] + " ".join(p["desc"] + p["name"] for p in d["products"]) + d["tagline"]
    if engine.ad_check(shown):
        errs.append(f"店铺页仍含夸大用语：{engine.ad_check(shown)}")
    return errs


def js_answers(shops: dict, items: list[tuple]) -> list[str] | None:
    node = shutil.which("node")
    if not node:
        return None
    payload = json.dumps({"shops": shops, "qs": [[s, q] for s, q, *_ in items]}, ensure_ascii=False)
    code = ("const A=require(process.argv[1]);let d='';process.stdin.on('data',c=>d+=c).on('end',()=>{"
            "const x=JSON.parse(d);console.log(JSON.stringify(x.qs.map(([s,q])=>A.answer(x.shops[s],q).answer)))})")
    r = subprocess.run([node, "-e", code, str(HERE / "frontend" / "agent.js")], input=payload, capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    return json.loads(r.stdout) if r.returncode == 0 else None


def main() -> dict:
    t0 = time.perf_counter()
    shops = {}
    pipeline_ms = {}
    for s in SAMPLES:
        t = time.perf_counter()
        d = engine.parse(s["sentences"])
        shop, _ = engine.finalize(d)
        pipeline_ms[s["id"]] = round((time.perf_counter() - t) * 1000, 2)
        shops[s["id"]] = engine.public_view(shop)
    qa_rows, ok = [], 0
    for sid, q, must, must_not in QA:
        a = engine.answer(shops[sid], q)
        good = all(m in a["answer"] for m in must) and not any(m in a["answer"] for m in must_not)
        ok += good
        qa_rows.append({"shop": sid, "q": q, "answer": a["answer"], "intent": a["intent"], "ok": good,
                        "unanswerable": NO in must})
    unans = [r for r in qa_rows if r["unanswerable"]]
    js = js_answers(shops, QA)
    parity = None if js is None else sum(1 for r, j in zip(qa_rows, js) if r["answer"] == j) / len(js)
    parse_rows, pok, fields = [], 0, 0
    for sents, exp in PARSE:
        d = engine.parse(sents)
        errs = check_parse(d, exp)
        pok += not errs
        parse_rows.append({"sentences": sents, "ok": not errs, "errors": errs, "name": d["name"],
                           "products": [(p["name"], p["price"], p["unit"]) for p in d["products"]],
                           "catches": [c["terms"] for c in d["ad_catches"]]})
    res = {
        "qa_total": len(QA), "qa_correct": ok, "qa_accuracy": round(ok / len(QA), 4),
        "unanswerable_total": len(unans), "unanswerable_honest": sum(r["ok"] for r in unans),
        "js_python_same_answer": parity,
        "parse_total": len(PARSE), "parse_all_fields_correct": pok, "parse_accuracy": round(pok / len(PARSE), 4),
        "pipeline_ms_per_shop": pipeline_ms,
        "eval_seconds": round(time.perf_counter() - t0, 2),
        "qa": qa_rows, "parse": parse_rows,
    }
    (HERE / "eval_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    return res


if __name__ == "__main__":
    r = main()
    for row in r["qa"]:
        if not row["ok"]:
            print("问答错误", row["shop"], row["q"], "->", row["answer"])
    for row in r["parse"]:
        if not row["ok"]:
            print("解析错误", row["sentences"][0][:20], row["errors"])
    print(f"问答准确率 {r['qa_correct']}/{r['qa_total']} = {r['qa_accuracy']:.1%}；"
          f"无法回答的问题如实说明 {r['unanswerable_honest']}/{r['unanswerable_total']}；"
          f"JS 与 Python 答案一致率 {r['js_python_same_answer']}")
    print(f"解析全字段正确 {r['parse_all_fields_correct']}/{r['parse_total']}；单店流水线耗时 {r['pipeline_ms_per_shop']} ms")
