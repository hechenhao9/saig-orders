"""文案：小红书 / 大众点评文案模板（读店铺资料和菜单价格），以及广告法极限词、功效词检查。"""
from __future__ import annotations

import re

# 《广告法》第九条常见极限用语 + 餐饮常见功效/医疗暗示用语。命中即拦截导出，需店主改掉。
BANNED = {
    "极限词": ["最", "第一", "唯一", "首家", "首个", "首选", "顶级", "顶尖", "极致", "极品", "绝无仅有", "独一无二",
            "史无前例", "万能", "国家级", "世界级", "全网", "全国", "全城", "销量冠军", "冠军", "No.1", "NO.1", "TOP1",
            "Top1", "百分百", "100%", "正宗", "老字号", "祖传", "秘制", "独家", "王牌", "无敌", "完美", "永久",
            "绝对", "100分", "零添加", "纯天然", "史上", "国货之光", "天花板", "必吃", "全球"],
    "功效词": ["养生", "降火", "去火", "清热", "解毒", "排毒", "祛湿", "去湿", "减肥", "瘦身", "美容", "养颜", "滋补",
            "补肾", "壮阳", "治疗", "治愈", "疗效", "药效", "防癌", "抗癌", "增强免疫", "提高免疫", "降血压", "降血糖",
            "降血脂", "健脾", "开胃", "助消化", "保健", "延年益寿", "无副作用", "健康", "营养丰富"],
}
# words that contain a banned substring but are fine (e.g. 最后/最近 are not superlatives about the product)
ALLOW = ["最后", "最近", "最低消费", "最早", "最晚", "最多可", "最少"]


def check(text: str) -> list[dict]:
    """Return every hit: {"word", "type", "start", "end"}."""
    hits = []
    masked = text
    for a in ALLOW:
        masked = masked.replace(a, "\0" * len(a))
    for typ, words in BANNED.items():
        for w in sorted(words, key=len, reverse=True):
            for m in re.finditer(re.escape(w), masked):
                s, e = m.span()
                if any(h["start"] <= s < h["end"] for h in hits):
                    continue
                hits.append({"word": w, "type": typ, "start": s, "end": e})
    return sorted(hits, key=lambda h: h["start"])


def price_of(menu: list[dict], name: str) -> str:
    for m in menu:
        if m["name"] == name:
            return f"{m['price'] / 100:.2f}".rstrip("0").rstrip(".")
    return "?"


def default_copy(shop: dict, menu: list[dict]) -> dict:
    p = lambda n: price_of(menu, n)  # noqa: E731
    sides = [m for m in menu if m["category"] in ("小菜", "饮品")][:6]
    side_line = "、".join(f"{m['name']}{p(m['name'])}元" for m in sides)
    xhs_title = "老街小店的鱼籽炸酱面，现拌现吃"
    xhs_body = (
        f"在{shop.get('city', '武汉')}老街吃到一碗很下饭的鱼籽炸酱面🍜\n\n"
        f"📍{shop['name']}\n"
        f"招牌鱼籽炸酱面 {p('鱼籽炸酱面')} 元一碗：手工碱水面，肉末炸酱是现炒的，上面铺一层橙色的鱼籽，"
        f"配黄瓜丝和豆芽。\n\n"
        "怎么拌：先把鱼籽和酱拨到中间，筷子从碗底往上挑，拌二十来下，每一口都能吃到鱼籽的颗粒感。"
        "喜欢酸的加一勺醋，喜欢辣的加辣油。\n\n"
        f"小菜饮品：{side_line}。\n"
        f"一个人可以点单人套餐（{p('单人套餐')}元，面+卤蛋+酸梅汤），两个人点双人套餐 {p('双人套餐')} 元。\n\n"
        f"⏰营业时间：{shop['hours']}\n"
        "坐下扫桌上的二维码就能点单，堂食打包都行，自愿加入会员可以攒积分。\n\n"
        "（图片为AI生成示意图，以店内实物为准）")
    tags = ["#武汉美食", "#炸酱面", "#鱼籽炸酱面", "#江岸美食", "#老街小店", "#一人食", "#面食"]
    dp_title = f"{shop['name']}｜鱼籽炸酱面"
    dp_body = (
        f"【招牌】鱼籽炸酱面 {p('鱼籽炸酱面')} 元/碗，双份鱼籽 {p('双份鱼籽炸酱面')} 元，牛肉炸酱面 {p('牛肉炸酱面')} 元，"
        f"素炸酱面 {p('素炸酱面')} 元，儿童小份 {p('儿童小份炸酱面')} 元。\n"
        f"【套餐】单人套餐 {p('单人套餐')} 元（面+卤蛋+酸梅汤）；双人套餐 {p('双人套餐')} 元。\n"
        f"【小菜饮品】{side_line}。\n"
        "【口味】炸酱偏咸香不辣，需要辣可以自己加辣油；素炸酱面不含肉和鱼籽。\n"
        "【过敏提示】面和酱含小麦、大豆，鱼籽类菜品含鱼，卤蛋含蛋，有过敏请先问店员。\n"
        "【点单】到店扫桌码点单，可堂食可打包；会员自愿加入，随时一键退订。\n"
        f"【地址】{shop['address']}\n【营业时间】{shop['hours']}\n"
        "（配图为AI生成示意图，以实物为准）")
    return {"xhs_title": xhs_title, "xhs_body": xhs_body, "xhs_tags": " ".join(tags),
            "dp_title": dp_title, "dp_body": dp_body}


def check_copy(copy: dict) -> dict:
    res = {}
    for k, v in copy.items():
        res[k] = check(v or "")
    title = copy.get("xhs_title", "")
    return {"hits": res, "total": sum(len(v) for v in res.values()),
            "title_len": len(title), "title_ok": 0 < len(title) <= 20}
