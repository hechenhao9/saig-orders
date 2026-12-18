"""Voice / text command parser shared by speech recognition and the typed command box.

Deterministic: normalise -> exact phrase hit -> fuzzy match (character bigram overlap + edit-similarity),
tolerant to common speech-recognition homophones (上港/上刚, 修息 ...).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

INTENTS = [
    # intent, label, phrases
    ("start", "开始上岗", ["开始上岗", "上岗", "开始工作", "开工", "上班打卡", "打卡上班", "我上岗了", "开始值班"]),
    ("break", "休息", ["休息", "开始休息", "暂停", "歇一会", "休息一下", "我要休息"]),
    ("resume", "结束休息", ["结束休息", "继续上岗", "继续工作", "休息结束", "回来了", "继续"]),
    ("end", "结束上岗", ["结束上岗", "下岗", "下班", "收工", "结束工作", "下班打卡", "打卡下班", "我下班了"]),
    ("today", "今天几点上班", ["今天几点上班", "今天什么时候上班", "今天的班", "今天上什么班", "今天排班", "几点上班"]),
    ("schedule", "我的排班", ["我的排班", "排班", "班表", "看排班", "这周排班", "本周排班", "我的班"]),
    ("pay", "本周结算", ["本周工资", "工资", "结算", "本周结算", "这周工资", "挣了多少", "多少钱", "薪水", "工时"]),
    ("timer", "上岗多久了", ["上岗多久了", "上了多久", "工作多久了", "现在多久了", "计时"]),
    ("training", "培训", ["培训", "去培训", "在线培训", "学习", "培训打卡"]),
    ("bigger", "放大字体", ["放大字体", "大字", "字大一点", "放大", "字体放大", "大字模式"]),
    ("smaller", "恢复字体", ["缩小字体", "恢复字体", "字小一点", "缩小", "正常字体"]),
    ("contrast", "高对比", ["高对比", "高对比度", "对比度", "切换对比", "看不清"]),
    ("repeat", "再说一遍", ["再说一遍", "重复", "没听清", "朗读", "读一下"]),
    ("mute", "停止朗读", ["停止朗读", "别说了", "安静", "关闭朗读"]),
    ("help", "帮助", ["帮助", "怎么用", "能说什么", "有哪些命令", "说明", "帮我"]),
    ("logout", "退出登录", ["退出登录", "退出", "注销"]),
]

# common recognition slips -> intended characters
HOMOPHONES = {"上港": "上岗", "上刚": "上岗", "上钢": "上岗", "下港": "下岗", "下刚": "下岗", "修息": "休息", "休西": "休息",
              "排版": "排班", "派班": "排班", "结帐": "结算", "节算": "结算", "公资": "工资", "高对币": "高对比", "帮注": "帮助"}

NEGATIONS = ("不要", "别", "不用", "取消")
_PUNCT = re.compile(r"[\s，。！？、,.!?；;：:“”\"'（）()…~～]+")


def normalize(text: str) -> str:
    t = _PUNCT.sub("", (text or "").strip().lower())
    for k in ("请", "吧", "呀", "啊", "呢", "嗯", "哦", "麻烦"):
        t = t.replace(k, "")
    for a, b in HOMOPHONES.items():
        t = t.replace(a, b)
    return t


def _bigrams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def _sim(t, p):
    if not t:
        return 0.0
    if p in t:
        return 1.0 if len(p) >= 2 or t == p else 0.9
    sm = SequenceMatcher(None, t, p).ratio()
    bt, bp = _bigrams(t), _bigrams(p)
    jac = len(bt & bp) / max(1, len(bp))
    return max(sm, 0.95 * jac)


def parse(text: str):
    """-> dict(intent, label, confidence, matched, normalized). intent None when nothing fits."""
    raw = text or ""
    t = normalize(raw)
    best = (0.0, None, None, None)
    for intent, label, phrases in INTENTS:
        for p in phrases:
            s = _sim(t, p)
            # prefer the longer, more specific phrase on ties ("结束休息" over "休息")
            key = (s, len(p))
            if key > (best[0], len(best[3] or "")):
                best = (s, intent, label, p)
    score, intent, label, matched = best
    if any(n in t for n in NEGATIONS) and intent not in ("mute",):
        return {"intent": None, "label": None, "confidence": round(score, 2), "matched": matched, "normalized": t,
                "reason": "听到否定词，没有执行"}
    if score < 0.6:
        return {"intent": None, "label": None, "confidence": round(score, 2), "matched": matched, "normalized": t,
                "reason": "没有听懂"}
    return {"intent": intent, "label": label, "confidence": round(score, 2), "matched": matched, "normalized": t}


def help_list():
    return [{"intent": i, "label": l, "examples": p[:3]} for i, l, p in INTENTS]
