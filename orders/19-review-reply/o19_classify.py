"""评价分类：规则引擎（评委一）+ 点评情感模型（评委二）合议，分好评 / 中评 / 差评，并标出问题方面和紧急程度。

规则引擎专为小面馆外卖写：否定（"不咸""没坨"是夸）、转折（"但是/不过/就是/可惜"后半句更重要）、
让步（"虽然…但…""除了…其他…"）、反讽（"真是谢谢""好家伙""数得过来"）、食品安全（头发、虫子、拉肚子 → 紧急）。
两位评委意见不一致或把握不大时，标「待店主确认」，由店主一键改判。
"""
from __future__ import annotations

import re

ASPECTS = {
    "口味": ["咸", "淡", "甜", "辣", "腥", "糊", "味道", "口味", "好吃", "难吃", "香", "酱", "油", "腻", "鲜", "入味", "下饭", "酸"],
    "分量": ["分量", "份量", "量", "少得", "太少", "数得过来", "几粒", "吃不饱", "吃撑", "管饱", "一小碗", "面少", "就这么一点"],
    "等待配送": ["等了", "等位", "排队", "慢", "送达", "送到", "骑手", "配送", "出餐", "小时", "分钟", "凉", "不热", "快"],
    "包装": ["包装", "洒", "漏", "撒", "打包盒", "破了", "盒"],
    "卫生安全": ["头发", "虫", "异物", "塑料", "钢丝", "拉肚子", "肚子", "胃疼", "胃不舒服", "不新鲜", "变质", "异味", "发黄", "蔫",
             "卫生", "干净", "油腻腻", "桌子"],
    "服务": ["态度", "服务", "老板", "服务员", "店家", "电话", "没人接", "甩脸色", "爱答不理", "热情", "备注"],
    "价格": ["贵", "价格", "性价比", "实惠", "划算", "涨价", "不值", "块"],
    "出错漏送": ["送错", "少送", "漏送", "少了", "没放筷子", "忘了", "放了一", "备注"],
    "面条": ["面条", "坨", "夹生", "生的", "硬", "软", "劲道", "筋道", "弹牙", "嚼劲"],
}

URGENT = ["头发", "毛发", "虫", "蟑螂", "苍蝇", "蚊子", "异物", "塑料", "钢丝", "铁丝", "铁片", "玻璃", "沙子", "石子", "指甲",
          "创可贴", "纸屑", "拉肚子", "腹泻", "上吐下泻", "肚子不舒服", "肚子疼", "胃疼", "反胃", "吃坏", "变质", "馊", "发霉", "霉",
          "臭", "坏的", "发黑", "哈喇", "食物中毒", "呕吐", "吐了", "医院", "过敏", "不新鲜", "异味", "夹生", "生的"]

STRONG_NEG = ["难吃", "没法吃", "不能吃", "扔了", "扔进", "倒掉", "恶心", "垃圾", "再也不", "不会再", "失望", "踩雷", "差评",
              "一星", "退款", "退钱", "离谱", "吓人", "坑", "虚假宣传", "图片完全不符", "态度恶劣", "态度极差", "态度很差", "态度差",
              "爱答不理", "甩脸色", "服了", "敢卖", "越来越难吃", "差远了", "难吃到", "没人接", "联系不上", "差劲", "太差",
              "很差", "极差", "吃不了", "拌不开", "头发", "虫", "塑料", "钢丝", "拉肚子", "不舒服", "胃疼", "不新鲜", "异味",
              "送错", "少送", "漏送", "夹生", "生的", "发苦", "可怜", "糊味", "一股", "全坨", "坨成", "全撒", "撒得到处",
              "洒了一袋", "全是汤", "早凉", "凝固", "两个小时", "一个多小时", "一个半小时", "一个小时", "五十分钟",
              "四十分钟", "退步", "堪忧", "浪费钱", "缩水", "挂电话", "骂人", "没人理", "取消", "差"] + URGENT
NEG = ["咸", "太慢", "慢", "贵", "少", "坨", "凉", "洒", "漏", "撒", "腻", "油", "腥", "硬", "软", "蔫", "发黄", "不热", "不太热", "不够热", "油腻", "等太久",
       "太久", "简陋", "不值", "忘了", "没看到", "破", "太辣", "太甜", "偏甜", "不太新鲜", "不新鲜", "吃不饱", "糊", "苦", "乱",
       "不好", "不行", "差", "比上次差", "不如", "不太好", "油", "等了", "排了", "放了一"]
MILD = ["有点", "有些", "偏", "稍微", "稍", "略", "一点点", "不太", "不怎么", "了点", "一点"]
POS = ["好吃", "香", "鲜", "不错", "满意", "推荐", "回购", "还来", "再来", "劲道", "筋道", "弹牙", "嚼劲", "入味", "足", "实在",
       "热乎", "很快", "快", "干净", "卫生", "放心", "用心", "细心", "热情", "划算", "实惠", "性价比", "管饱", "吃撑", "吃饱",
       "好", "棒", "赞", "绝", "满分", "五星", "爱", "喜欢", "精光", "下饭", "开胃", "爽口", "脆", "过瘾", "值得", "没毛病",
       "没失望", "没让人失望", "惊喜", "意外", "可以可以", "👍", "无敌", "强烈推荐", "稳定", "解腻", "刚好", "合适", "清爽",
       "颗颗分明", "颗粒感", "解腻", "不油腻", "不腥", "刚好", "没得说", "没话说", "满足", "谢谢", "严严实实", "厚", "结实", "舒服", "鲜美", "香浓", "浓"]
MID = ["还行", "一般", "凑合", "中规中矩", "马马虎虎", "及格", "普通", "还能吃", "还可以", "还好", "正常", "算中上", "三星",
       "不难吃也不惊艳", "没什么特别", "没啥特色", "可以接受", "还能接受", "没有想象", "没有宣传", "没有朋友说的", "不如以前",
       "也还能吃", "倒是", "不过还能", "能接受", "中上", "整体可以", "整体还行", "整体还可以"]
# 否定 + 负面词 = 正面（"不咸""不腻""没坨""没洒"）；否定 + 正面词 = 负面（"不好吃""不新鲜"）
NEGATORS = ["不", "没", "没有", "别", "无", "不会", "未"]
CONTRAST = ["但是", "但", "可是", "不过", "就是", "可惜", "只是", "然而", "却", "其他都", "其它都", "其余都"]
IRONY = [r"真是谢谢", r"谢谢你们了", r"感谢店家让我", r"感谢.*让我.*(等|饿)", r"好家伙", r"呵呵", r"厉害了", r"好极了[，,。!！]",
         r"数得过来", r"精打细算", r"好吃到.*(扔|垃圾)", r"给骑手的", r"熟悉的(咸|味道，熟悉)", r"服了", r"不配",
         r"(真|太)(行|棒|好)了?[，,].*(凉|坨|咸|等|扔|洒)", r"买了一碗咸菜", r"能坨成", r"真会", r"佩服"]
POS_SAFE = {"不错", "没毛病", "没失望", "没让人失望", "没坨", "没洒", "不腥", "不腻", "不咸", "不辣", "不难吃"}


def _clauses(text: str) -> list[tuple[str, bool]]:
    """Split into clauses; second item marks a clause that comes after a contrast word."""
    parts = re.split(r"[，,。.!！？?；;、~～\s]+", text)
    out = []
    after = False
    for p in parts:
        if not p:
            continue
        hit = None
        for c in CONTRAST:
            i = p.find(c)
            if i >= 0 and not (c == "就是" and p.startswith("就是") is False and i > 0 and p[i - 1] in "还都"):
                if c == "但" and p[i:i + 2] in ("但是",):
                    pass
                hit = (i, c)
                break
        if hit and hit[0] > 0:
            out.append((p[:hit[0]], after))
            out.append((p[hit[0] + len(hit[1]):], True))
            after = True
        elif hit:
            out.append((p[len(hit[1]):], True))
            after = True
        else:
            out.append((p, after))
    return out


def _negated(clause: str, idx: int) -> bool:
    pre = clause[max(0, idx - 4):idx]
    for n in NEGATORS:
        for mid in ("", "太", "怎么", "那么", "会", "算", "是很", "一点都", "一点", "都", "让人", "让我", "有"):
            if pre.endswith(n + mid):
                return True
    return pre.endswith("一点都没") or pre.endswith("一点没") or pre.endswith("一点都不")


def _find(clause: str, words: list[str]) -> list[tuple[int, str]]:
    hits, used = [], set()
    for w in sorted(words, key=len, reverse=True):
        start = 0
        while True:
            i = clause.find(w, start)
            if i < 0:
                break
            span = set(range(i, i + len(w)))
            if not span & used:
                hits.append((i, w))
                used |= span
            start = i + 1
    return hits


def clause_score(c: str) -> dict:
    s = {"pos": 0.0, "neg": 0.0, "strong": 0.0, "mild": 0.0, "mid": 0.0}
    c = c.replace("凉拌", "拌菜")  # 菜名里的"凉"不是投诉
    c = re.sub(r"(咸淡|咸甜|甜咸|酸甜|软硬|辣度|油量|分量|份量)(刚好|刚刚好|适中|正好|合适|可以)", "刚好", c)
    c = re.sub(r"备注(了|的)?(少放|不要|不放|少|免|多放|多加|加)\S{0,3}?(?=[真都也就还没$]|$)", "备注", c)
    if re.search(r"(可以|希望|建议|要是能)再.{1,3}一?点", c):
        s["mild"] += 1
        c = re.sub(r"(可以|希望|建议|要是能)再.{1,3}一?点", "", c)
    # 比较句："没有堂食好吃""不如以前香" 是小不满
    if re.search(r"(没有|不如|没).{0,6}(好吃|好|香|多|热)", c):
        s["mild"] += 1
        c = re.sub(r"(没有|不如|没)(.{0,6})(好吃|好|香|多|热)", r"\1\2", c)
    for i, w in _find(c, MID):
        s["mid"] += 1
    if c.strip() in ("能吃", "也能吃"):
        s["mid"] += 1
    taken = set()
    for i, w in _find(c, STRONG_NEG):
        if w == "差" and ("差不多" in c or "差点" in c):
            continue
        if _negated(c, i):
            continue
        if len(w) == 1 and any(m in c[max(0, i - 3):i + 4] for m in MILD):
            s["mild"] += 1  # "差一点" 是小不满
            taken |= {i}
            continue
        s["strong"] += 1
        taken |= set(range(i, i + len(w)))
    for i, w in _find(c, NEG):
        if set(range(i, i + len(w))) & taken:
            continue
        if _negated(c, i):
            s["pos"] += 0.7  # 不咸、不腻、没坨
            continue
        mild = any(m in c[max(0, i - 4):i + len(w) + 3] for m in MILD)
        s["mild" if mild else "neg"] += 1
        taken |= set(range(i, i + len(w)))
    for i, w in _find(c, POS):
        if set(range(i, i + len(w))) & taken:
            continue
        if w in ("好",) and any(c[max(0, i - 2):i + 2].find(x) >= 0 for x in ("还好", "好家伙", "好极")):
            continue
        if _negated(c, i) and w not in POS_SAFE:
            s["neg"] += 1  # 不好吃、不新鲜
            continue
        if w in ("快",) and "不快" in c:
            continue
        if w in ("卫生", "干净", "服务", "态度") and re.search(w + r".{0,2}(差|堪忧|不好|不行|一般|恶劣)", c):
            continue
        s["pos"] += 1
    return s


def aspects(text: str) -> list[str]:
    return [a for a, ws in ASPECTS.items() if any(w in text for w in ws)]


def urgent(text: str) -> bool:
    return any(w in text for w in URGENT)


_LAST: dict = {}


def rules(text: str, stars: int | None = None) -> dict:
    t = text.strip()
    why = []
    _LAST.clear()
    if any(re.search(p, t) for p in IRONY):
        why.append("反讽句式")
        return {"label": "差评", "conf": 0.85, "why": why}
    if re.search(r"备注.{0,8}(不要|别|少|不放|免).{0,10}(结果|还是|却|照样|照放|都放)", t):
        why.append("没按备注做")
        return {"label": "差评", "conf": 0.85, "why": why}
    if urgent(t):
        why.append("食品安全/出错类问题")
        return {"label": "差评", "conf": 0.95, "why": why}
    cl = _clauses(t)
    tot = {"pos": 0.0, "neg": 0.0, "strong": 0.0, "mild": 0.0, "mid": 0.0}
    last_after = None
    concession = bool(re.search(r"虽然|虽说|除了", t))
    for c, after in cl:
        s = clause_score(c)
        for k in tot:
            tot[k] += s[k]
        if after:
            last_after = s
    pos, neg, strong, mild, mid = tot["pos"], tot["neg"], tot["strong"], tot["mild"], tot["mid"]
    _LAST["tot"], _LAST["after"], _LAST["concession"] = dict(tot), dict(last_after or {}), concession
    if strong >= 1 and not (concession and last_after and last_after["pos"] > 0 and last_after["strong"] == 0):
        why.append("明确不满")
        return {"label": "差评", "conf": 0.9 if strong >= 1.5 or pos == 0 else 0.7, "why": why}
    # 让步后转好："虽然贵一点但好吃""送得慢了点，不过面没坨很好吃"
    if last_after is not None and last_after["pos"] > 0 and last_after["neg"] == 0 and last_after["strong"] == 0 \
            and last_after["mid"] == 0 and (neg + mild) > 0 and (concession or neg + mild <= 1.5):
        why.append("让步后转为满意")
        return {"label": "好评", "conf": 0.75, "why": why}
    if (neg + mild) > 0 and (pos > 0 or mid > 0):
        why.append("有夸有怨")
        return {"label": "中评", "conf": 0.75, "why": why}
    if neg >= 2 and pos == 0 and mid == 0:
        why.append("多处不满")
        return {"label": "差评", "conf": 0.75, "why": why}
    if neg == 1 and mild == 0 and pos == 0 and mid == 0:
        why.append("有明显问题")
        return {"label": "差评", "conf": 0.55, "why": why}
    if mild > 0:
        why.append("小问题")
        return {"label": "中评", "conf": 0.7, "why": why}
    if mid > 0:
        why.append("评价一般")
        return {"label": "中评", "conf": 0.8 if pos == 0 else 0.6, "why": why}
    if pos > 0:
        why.append("满意")
        return {"label": "好评", "conf": 0.9 if pos >= 2 else 0.75, "why": why}
    if stars:
        return {"label": "好评" if stars >= 4 else "中评" if stars == 3 else "差评", "conf": 0.6, "why": ["只看星级"]}
    return {"label": "中评", "conf": 0.3, "why": ["没识别出明确态度"]}


def fuse(text: str, stars: int | None, p_pos: float | None) -> dict:
    """Combine the rule engine, the model and the star rating. Returns label, confidence and whether the owner should check."""
    r = rules(text, stars)
    label, conf, why = r["label"], r["conf"], list(r["why"])
    review = False
    if p_pos is not None:
        m = "好评" if p_pos >= 0.8 else "差评" if p_pos <= 0.08 else "中评"
        why.append(f"模型正面概率 {p_pos:.2f}")
        if conf < 0.6:  # 规则拿不准：听模型的
            label, conf = m, max(conf, 0.6)
            why.append("规则把握小，采用模型判断")
        elif (label == "好评" and p_pos < 0.2) or (label == "差评" and p_pos > 0.9):
            review = True
            why.append("两位评委意见相反")
        elif label != m and abs(["差评", "中评", "好评"].index(label) - ["差评", "中评", "好评"].index(m)) == 1 \
                and conf < 0.75:
            review = True
            why.append("两位评委有分歧")
    if stars:
        s = "好评" if stars >= 4 else "中评" if stars == 3 else "差评"
        if s != label:
            if abs(["差评", "中评", "好评"].index(s) - ["差评", "中评", "好评"].index(label)) == 2:
                review = True
                why.append(f"星级 {stars} 与文字相反")
            elif stars <= 2 and label == "中评":
                label = "差评"
                why.append(f"给了 {stars} 星，按差评处理")
    if conf < 0.5:
        review = True
    return {"label": label, "conf": round(conf, 2), "why": why, "review": review, "aspects": aspects(text),
            "urgent": urgent(text)}
