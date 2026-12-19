"""回复草稿：引用顾客说的具体那句话，按问题方面给出具体做法；三种语气；换说法不重样。

只写店里真的能做到的事（"按备注做""面酱分装""私信订单号核查"），不承诺赔偿金额，不用极限词和功效说法。
草稿里永远不出现顾客昵称、手机号、地址、订单号；发出前再查一遍，查出来就拦住。
可选接入大模型（OpenAI 兼容接口），大模型的稿子也要过同样的检查，不通过就退回模板稿。
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import o19_classify as C  # noqa: E402

TONES = ["亲切", "正式", "简短"]

# 每个问题方面：店里能落实的具体做法（几种说法轮换）
ACTIONS = {
    "咸": ["今天起每锅炸酱出锅前由当班师傅尝咸淡再装盒；您下次备注「少酱」或「酱分装」，我们按备注做",
          "我们把炸酱的盐量往回调了，出餐前会先尝一口；口味偏淡的话备注「少酱」就行"],
    "甜": ["酱里的糖我们会减一些；您也可以备注「少糖」，后厨看得到"],
    "辣": ["辣度我们会按备注严格做，看不到备注的情况我们已在出餐单上把备注字号放大"],
    "油": ["炸酱出锅会多控一会儿油，拌面的油量也减一点"],
    "腥": ["鱼籽每天开店前检查新鲜度，当天用不完的不过夜；这一单我们会追查批次"],
    "糊": ["那锅酱可能炒过了火，已经提醒师傅控制火候，有糊味的酱一律不出"],
    "淡": ["酱量我们会按标准勺盛，觉得淡可以备注「多酱」，不另收费"],
    "分量": ["面和鱼籽都按克称量出餐，我们会核对这一单的出餐记录，确实少了就给您补上",
           "每碗按标准称重装盒，这单我们会查出餐记录；分量不够的地方，请私信订单号给我们补"],
    "等待配送": ["高峰时段我们加了一个人专门打包，出餐后会尽快交给骑手；超过约定时间的单子我们会主动联系您",
             "中午高峰我们会提前备好面和酱，缩短出餐时间；配送慢的情况我们也会向平台反馈"],
    "凉": ["外卖我们改成面酱分装、碗口加盖，尽量让面到手还是热的"],
    "包装": ["汤汁类改用带封口的杯子，再单独套一层袋子，避免路上洒漏",
           "打包盒换成卡扣更紧的款式，汤和面分开装"],
    "坨": ["外卖面我们改为面酱分装、面条单独过一遍凉水再拌油，送到也好拌开",
          "外卖的面会少煮半分钟并拌少量油，减少路上坨在一起"],
    "生": ["这碗面没煮透是我们的失误，已提醒煮面师傅按计时器出锅"],
    "卫生安全": ["这是严重的问题，我们当天就排查后厨和这批食材。请您通过平台私信把照片和订单发给我们，按平台规则全额退款",
             "我们会立即检查后厨和当批原料；麻烦您私信照片和订单，我们按平台规则全额退款并告诉您核查结果"],
    "服务": ["已经和当班同事复盘了这件事，以后有疑问会先耐心说明",
           "我们会提醒前台和接电话的同事，顾客的问题要先听完再答"],
    "出错漏送": ["出餐单我们会再核对一遍，漏的、错的部分请私信订单号，我们补送或退款",
             "以后打包封袋前对着小票逐项核对；这单请私信订单号，我们给您补上"],
    "备注": ["后厨出餐单上的备注已经改成加粗显示，按备注做是我们该做到的"],
    "价格": ["想吃得划算可以试试单人套餐（面 + 卤蛋 + 酸梅汤），价格在菜单里都标清楚了",
           "价格我们会尽量稳住，单人套餐会更划算一些"],
    "硬软": ["面条的软硬我们会统一煮面时间；喜欢偏硬或偏软可以备注，后厨照做"],
    "环境": ["高峰时段我们会勤擦桌面，餐具和桌面每天收工消毒"],
}
# 方面 → 用哪组做法（按评论里出现的词挑）
SAFETY = [w for w in C.URGENT if w not in ("夹生", "生的")] + ["苍蝇", "卫生堪忧", "残渣"]
TRIGGERS = [
    ("卫生安全", SAFETY), ("出错漏送", ["送错", "少送", "漏送", "少给", "没给", "没放筷", "忘了放", "忘了给", "只送了", "少了一",
                                  "少了个", "少了两", "少了酸梅", "少了卤蛋", "明显没放"]),
    ("备注", ["备注"]), ("包装", ["洒", "漏", "撒", "包装", "破了", "裂开", "封好"]), ("坨", ["坨", "结块", "粘", "成块", "泡烂"]),
    ("生", ["夹生", "生的", "没煮"]), ("凉", ["凉了", "不热", "冷的", "凉面", "不太热", "是冷"]),
    ("等待配送", ["等了", "慢", "小时", "分钟", "排队", "催", "取消", "两个钟"]),
    ("分量", ["分量", "份量", "量少", "量太少", "量有点少", "量偏少", "吃不饱", "数得过来", "几粒", "一粒", "缩水", "抠", "小气",
            "就这么一点", "一小碗", "少得", "面少", "鱼籽有点少", "鱼籽太少", "比例", "仓鼠", "放大镜"]),
    ("咸", ["咸", "齁"]), ("甜", ["太甜", "偏甜", "比较甜", "有点甜", "好甜"]), ("辣", ["辣"]), ("油", ["油"]), ("腥", ["腥"]),
    ("糊", ["糊"]), ("淡", ["淡"]),
    ("服务", ["态度", "服务员", "爱答不理", "甩脸", "骂", "挂电话", "没人接", "没人理", "吵架", "不承认"]),
    ("价格", ["贵", "价格", "不值", "涨"]), ("硬软", ["硬", "软", "粗"]), ("环境", ["环境", "挤", "黏"]),
]
PRAISE = {  # 只写店里真实的做法（与 #17 菜单描述一致）
    "牛肉": "牛肉每天现卤", "香菇": "素酱里的香菇丁和豆干每天现炒", "鱼籽": "鱼籽是每天开店前现拌的",
    "黄瓜": "配菜每天早上现切", "卤蛋": "卤蛋是店里自己卤的", "酸梅汤": "酸梅汤是店里熬的",
    "包装": "外卖面酱分装是我们一直坚持的", "分开": "外卖面酱分装是我们一直坚持的", "快": "高峰期我们会提前备料，就是想让大家少等",
    "干净": "后厨和桌面每天收工都会清洁", "孩子": "儿童小份不放辣、面量少一些", "小份": "儿童小份不放辣、面量少一些",
    "劲道": "面条是手工碱水面，按计时出锅", "筋道": "面条是手工碱水面，按计时出锅", "面条": "面条是手工碱水面，按计时出锅",
    "酱": "炸酱是每天现炒的",
}
BANNED = ["亲亲", "亲~", "亲，", "感谢您的支持", "我们会继续努力", "欢迎再次光临", "期待您的下次光临", "祝您生活愉快",
          "给您带来不便深表歉意", "最好", "最正宗", "第一", "顶级", "极致", "100%", "百分百", "治", "养生", "保健", "药",
          "包治", "绝对", "全网", "万能", "国家级"]
PLATFORM_URL = {"美团": "https://e.waimai.meituan.com/", "饿了么": "https://melody.shop.ele.me/",
                "大众点评": "https://e.dianping.com/"}

OPEN = {
    "好评": {"亲切": ["谢谢您专门写下这些！", "看到这条评价，后厨的师傅都很开心。", "谢谢您的认可，很高兴这碗面合您胃口。"],
           "正式": ["感谢您的评价。", "谢谢您抽空留下评价。"], "简短": ["谢谢您！", "谢谢夸奖！"]},
    "中评": {"亲切": ["谢谢您说得这么具体，这对我们很有用。", "谢谢您的真实反馈。"],
           "正式": ["感谢您的评价和建议。", "谢谢您如实反馈用餐感受。"], "简短": ["谢谢反馈。"]},
    "差评": {"亲切": ["对不起，这一单让您失望了。", "抱歉，这次没做好。"],
           "正式": ["非常抱歉，这次用餐体验没有达到您的期望。", "向您郑重致歉。"], "简短": ["抱歉，这次是我们没做好。"]},
}
CLOSE = {
    "好评": {"亲切": ["下次想换个口味，跟我们说一声。", "我们会把这个味道守住。", "下回来记得跟我们说说还想吃什么。"],
           "正式": ["我们会保持现在的出品标准。"], "简短": [""]},
    "中评": {"亲切": ["您下次来可以直接跟我们说口味要求，我们照做。", "改好以后，希望您再给我们一次机会尝尝。"],
           "正式": ["改进后欢迎您再来品尝并指正。"], "简短": [""]},
    "差评": {"亲切": ["改进情况我们也会私信告诉您。", "这件事我们会负责到底。"],
           "正式": ["处理结果我们会通过平台私信告知您。"], "简短": [""]},
}


def key_quote(text: str, label: str) -> str:
    """The customer's own words worth quoting: the most negative clause for complaints, the most positive for praise."""
    cl = [c for c, _ in C._clauses(text) if 2 <= len(c) <= 30]
    if not cl:
        return ""
    def score(c):
        s = C.clause_score(c)
        bad = s["strong"] * 2 + s["neg"] + s["mild"] * 0.6 + (2 if C.urgent(c) else 0)
        topical = 0.8 if action_keys(c) else 0
        if label == "好评":
            return s["pos"] - bad + (0.5 if any(k in c for k in PRAISE) else 0)
        return bad + topical + (s["mid"] * 0.5 if label == "中评" else 0)
    best = max(cl, key=score)
    if score(best) <= 0:
        return ""
    return best[:18]


def action_keys(text: str) -> list[str]:
    out = []
    for k, words in TRIGGERS:
        if any(w in text for w in words) and k not in out:
            out.append(k)
    # 投诉面条软硬时不要同时出现"坨"之类重复做法
    return out[:3]


def praise_fact(text: str, quote: str = "") -> str:
    for src in (quote, text):
        for k, fact in PRAISE.items():
            if src and k in src and fact:
                return fact
    return ""


def complaint_keys(text: str) -> list[str]:
    """Action keys only from clauses that actually complain (so "份量足" is not read as a portion complaint)."""
    out = []
    for c, _ in C._clauses(text):
        s = C.clause_score(c)
        if s["strong"] + s["neg"] + s["mild"] > 0 or C.urgent(c):
            for k in action_keys(c):
                if k not in out:
                    out.append(k)
    return out[:3]


def draft(text: str, label: str, tone: str = "亲切", seed: int | None = None, avoid: list[str] | None = None) -> dict:
    """Template draft. seed changes the wording ("换一种说法"); avoid lists recent openers not to repeat."""
    if tone not in TONES:
        tone = "亲切"
    h = int(hashlib.md5(text.encode()).hexdigest()[:8], 16)
    rng = random.Random(h + (seed or 0) * 7919)
    opens = [o for o in OPEN[label][tone] if o not in (avoid or [])] or OPEN[label][tone]
    opener = rng.choice(opens)
    quote = key_quote(text, label)
    parts = [opener]
    if label == "好评":
        fact = praise_fact(text, quote)
        if quote:
            parts.append(f"您说「{quote}」，" + (f"{fact}，您留意到了，我们很高兴。" if fact else "这正是我们每天在用心做的。"))
        elif fact:
            parts.append(f"{fact}，谢谢您吃得出来。")
        # 好评里顺带提到的小问题也要回应
        small = [k for k in complaint_keys(text) if k not in ("价格",)]
        if small:
            parts.append("您提到的小问题我们也记下了：" + rng.choice(ACTIONS[small[0]]) + "。")
    else:
        if quote:
            parts.append(f"您说的「{quote}」，" + ("我们认真看了。" if label == "中评" else
                         "我们马上处理。" if C.urgent(text) else "确实是我们的问题。"))
        keys = complaint_keys(text) or action_keys(text)
        if "卫生安全" in keys:
            keys = ["卫生安全"] + [k for k in keys if k not in ("卫生安全", "生")][:1]
        acts = [rng.choice(ACTIONS[k]) for k in keys] or [
            "方便的话告诉我们是口味、分量还是速度不合心意，我们照着改" if label == "中评"
            else "麻烦您私信告诉我们具体哪里不满意，我们逐条改进并回复您"]
        if tone == "简短":
            acts = acts[:1]
        parts.append("；".join(acts) + "。")
    close = rng.choice(CLOSE[label][tone])
    if close:
        parts.append(close)
    reply = "".join(parts)
    if tone == "简短" and len(reply) > 70:
        reply = parts[0] + parts[-1] if label == "好评" else parts[0] + acts[0] + "。"
    return {"text": reply, "tone": tone, "quote": quote, "actions": action_keys(text), "engine": "模板",
            "opener": opener}


# ---------- checks before anything leaves the shop ----------

PHONE = re.compile(r"1[3-9]\d[\d*]{4}\d{4}|1[3-9]\d{9}|\d{3,4}-\d{7,8}")
ADDR = re.compile(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}(路|街|巷|大道|小区|花园|公寓|大厦)[\u4e00-\u9fa5A-Za-z0-9]{0,6}?\d+\s*(号|栋|幢|单元|楼|室)")
ORDERNO = re.compile(r"(订单号?|单号)[:：]?\s*\d{4,}|\d{10,}")
IDCARD = re.compile(r"\d{17}[\dXx]")


def privacy_issues(reply: str, review: dict | None = None) -> list[str]:
    out = []
    if PHONE.search(reply):
        out.append("含手机号或电话")
    if ADDR.search(reply):
        out.append("含具体地址")
    if ORDERNO.search(reply):
        out.append("含订单号")
    if IDCARD.search(reply):
        out.append("含证件号")
    nick = (review or {}).get("nickname") or ""
    core = nick.replace("*", "").replace("匿名用户", "").strip()
    if len(core) >= 2 and core in reply:
        out.append(f"含顾客昵称「{nick}」")
    for k in ("真实姓名", "家住", "住在"):
        if k in reply:
            out.append("可能含顾客个人信息")
    return out


def style_issues(reply: str, review_text: str) -> list[str]:
    out = []
    for b in BANNED:
        if b in reply:
            out.append(f"含套话/禁用词「{b}」")
    if len(reply) < 8:
        out.append("太短，没有回应具体内容")
    q = key_quote(review_text, "差评") + key_quote(review_text, "好评")
    specific = ("「" in reply) or any(w in reply for w in re.findall(r"[\u4e00-\u9fa5]{2}", q)[:6]) \
        or any(any(w in reply for w in ws) for _, ws in TRIGGERS if any(w in review_text for w in ws))
    if not specific:
        out.append("没有提到顾客说的具体内容（像套话）")
    return out


# 外卖平台规则明令禁止的回复：诱导好评/返现、引导私下联系、要求删改差评、刷单
RULES = [
    (re.compile(r"(加|添加|私信|联系).{0,4}(微信|vx|VX|wx|威信|QQ|qq)|微信号|vx[:：]?\s*\w{5,}"), "引导顾客私下联系（加微信/QQ）"),
    (re.compile(r"返现|返钱|返红包|红包返|好评.{0,6}(送|返|领|奖励)|(送|返).{0,6}好评|五星.{0,4}(送|返)"), "用好处换好评（返现/送东西换好评）"),
    (re.compile(r"(删|撤|改|修改|追评).{0,4}(差评|评价|评论)|(差评|评价).{0,4}(删掉|撤掉|改成好评)"), "要求顾客删除或修改评价"),
    (re.compile(r"刷单|刷好评|帮.{0,3}好评"), "刷单/刷好评"),
]


def rule_issues(reply: str) -> list[str]:
    return [why for rx, why in RULES if rx.search(reply)]


def check(reply: str, review: dict) -> dict:
    p = privacy_issues(reply, review)
    s = style_issues(reply, review.get("text", ""))
    r = rule_issues(reply)
    return {"privacy": p, "style": s, "rules": r, "ok": not p and not r}


def scrub(text: str) -> str:
    """Remove contact details from any text (used before a review is shown to an LLM)."""
    text = PHONE.sub("[电话已隐藏]", text)
    text = ADDR.sub("[地址已隐藏]", text)
    text = ORDERNO.sub("[单号已隐藏]", text)
    return IDCARD.sub("[证件号已隐藏]", text)


# ---------- optional LLM ----------

def llm_available() -> bool:
    return bool(os.environ.get("SHOP_LLM_BASE_URL") and os.environ.get("SHOP_LLM_API_KEY"))


def llm_draft(review: dict, label: str, tone: str, shop_facts: str, template: str) -> dict | None:
    if not llm_available():
        return None
    sys_prompt = (
        "你是小面馆店主，替自己回复外卖平台评价。要求：1) 先回应顾客说的具体那件事，可以引用原话；2) 只写店里能做到的具体改进，"
        "不承诺赔偿金额；3) 不写顾客昵称、电话、地址、订单号；4) 不用'亲亲''感谢您的支持''我们会继续努力'等套话，"
        "不用'最''第一'等极限词，不写任何功效说法；5) 语气：" + tone + "；6) 不超过 110 字；7) 只输出回复正文。")
    user = (f"店铺事实：{shop_facts}\n评价分类：{label}\n顾客评价（已去除联系方式）：{scrub(review['text'])}\n"
            f"参考稿（可改写）：{template}")
    body = json.dumps({"model": os.environ.get("SHOP_LLM_MODEL", "deepseek-chat"), "temperature": 0.7,
                       "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(os.environ["SHOP_LLM_BASE_URL"].rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + os.environ["SHOP_LLM_API_KEY"]})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            text = json.loads(r.read())["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
    if check(text, review)["privacy"] or any("禁用词" in s for s in style_issues(text, review["text"])):
        return None  # 大模型稿不过检查就不用
    return {"text": text, "tone": tone, "engine": "大模型", "quote": "", "actions": []}
