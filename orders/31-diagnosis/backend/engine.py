"""#31 企业 AI 转型快速诊断 — 离线诊断引擎。

对话问诊（≤10 问，按行业自适应）→ 关键词规则解析自由文本 → 五维成熟度评分（附证据）
→ 从模板库打分挑 3 个可落地智能体 → 人日 × 单价算价格区间（逐行公式）→ 路线图 → 报告结构。
全部规则在本文件和 catalog.py 中，可读可改；大模型（可选）只润色总结段落，失败或命中红线即回退。
"""
from __future__ import annotations

import copy
import math
import json
import re
import time

import guard
from catalog import (DATA, DEFAULT_SETTINGS, FLOWS, INDUSTRIES, PAIN_ORDER, PAINS, ROLES,
                     TEMPLATE_BY_ID,  # noqa: F401  供 app.py 与测试通过 engine.TEMPLATE_BY_ID 使用
                     TEMPLATES)

# ---------------------------------------------------------------- 问题定义
SIZE_OPTS = [("xs", "10 人以下"), ("s", "10–50 人"), ("m", "50–200 人"), ("l", "200–500 人"), ("xl", "500 人以上")]
STORE_OPTS = [("xs", "1–3 家门店"), ("s", "4–10 家门店"), ("m", "11–30 家门店"), ("l", "30 家以上门店")]
SIZE_FACTOR = {"xs": 0.3, "s": 0.6, "m": 1.0, "l": 2.0, "xl": 3.5}
IT_OPTS = [("none", "没有专职 IT（外包或老板兼管）"), ("part", "1 人兼职管电脑和网络"), ("team", "有 1–3 人的 IT 团队"),
           ("dev", "有自己的开发人员")]
IT_CAP = {"none": 0, "part": 1, "team": 2, "dev": 3}
OWNER_OPTS = [("boss", "老板/总经理亲自牵头"), ("biz", "业务部门负责人"), ("it", "IT/信息负责人"), ("none", "还没定人")]
COMP_OPTS = [("normal", "一般经营数据"), ("personal", "客户个人信息（手机号、地址等）"), ("secret", "合同、报价、图纸等商业机密"),
             ("health", "健康医疗信息"), ("minor", "未成年人信息")]
BUDGET_OPTS = [("b1", "5 万以内"), ("b2", "5–15 万"), ("b3", "15–40 万"), ("b4", "40 万以上"), ("unknown", "还没想好")]
BUDGET_HI = {"b1": 50000, "b2": 150000, "b3": 400000, "b4": math.inf, "unknown": None}
BUDGET_LO = {"b1": 0, "b2": 50000, "b3": 150000, "b4": 400000, "unknown": None}
TIME_OPTS = [("m1", "1 个月内先看到试点"), ("m3", "3 个月内"), ("m6", "半年内"), ("plan", "不着急，先做规划")]

KW = {
    "industry": {
        "mfg": ["厂", "制造", "加工", "五金", "机械", "生产", "配件", "模具", "注塑", "车间", "零部件", "电子"],
        "retail": ["门店", "餐饮", "茶饮", "奶茶", "咖啡", "超市", "零售", "便利店", "饭店", "餐厅", "火锅", "烘焙", "连锁", "店"],
        "prof": ["事务所", "设计", "咨询", "律所", "律师", "会计", "建筑", "广告", "财税", "记账", "工程", "代理"],
        "edu": ["培训", "教育", "学校", "课程", "辅导", "早教", "驾校", "学员", "托管"],
        "logi": ["物流", "快递", "运输", "货运", "仓储", "配送", "车队", "供应链", "货代"],
        "health": ["诊所", "医院", "口腔", "体检", "药店", "康复", "养老", "医疗", "医美", "门诊", "护理"],
        "other": ["其他", "其它", "别的"],
    },
    "pains": {
        "qa": ["回答", "咨询", "客服", "解答", "重复问", "问来问去", "答疑", "问题", "问同样"],
        "entry": ["录入", "录单", "抄", "手工", "单据", "下单", "订单", "输入", "填表"],
        "writing": ["写报告", "写方案", "写文", "写周报", "写标书", "写总结", "撰写", "报告", "方案", "文书", "周报", "标书", "文案"],
        "search": ["找资料", "查找", "检索", "案例", "找文件", "图纸", "翻资料", "找"],
        "reconcile": ["对账", "核对", "结算", "发票", "对不上"],
        "schedule": ["排班", "排产", "排课", "调度", "派车", "排期", "排程"],
        "sales": ["销售", "线索", "跟进", "回访", "续费", "招生", "获客"],
        "inspect": ["质检", "巡检", "检验", "点检", "检查"],
        "meeting": ["会议", "开会", "待办", "纪要"],
        "inventory": ["库存", "采购", "缺货", "补货", "备货", "订货"],
        "training": ["培训", "新人", "新员工", "带教", "上手"],
        "review": ["合同", "审核", "审阅", "条款"],
    },
    "data": {
        "im_work": ["企业微信", "企微", "钉钉", "飞书"],
        "excel": ["excel", "表格", "wps", "电子表"],
        "erp": ["erp", "进销存", "金蝶", "用友", "管家婆", "系统", "mes", "tms", "his"],
        "wechat": ["微信", "群"],
        "paper": ["纸", "手写", "单据本", "打印", "本子"],
        "docs": ["word", "pdf", "共享盘", "nas", "文档", "网盘", "文件"],
        "crm": ["crm", "会员", "客户管理"],
        "pos": ["收银", "pos", "美团", "饿了么", "外卖", "抖音", "点评", "平台"],
        "none": ["没有", "没什么", "几乎没", "啥也没"],
    },
    "it": {
        "dev": ["开发", "程序员", "研发", "技术团队", "写代码"],
        "team": ["it团队", "it部", "信息部", "两个", "三个", "2个", "3个", "2人", "3人", "几个"],
        "part": ["兼职", "1个", "一个", "网管", "1人", "一人"],
        "none": ["没有", "无", "外包", "老板", "不懂"],
    },
    "owner": {  # 顺序即优先级
        "none": ["没定", "还没", "不知道", "不确定"],
        "it": ["it", "信息", "技术"],
        "boss": ["老板", "总经理", "我自己", "董事长", "我来", "创始人", "合伙人", "总"],
        "biz": ["业务", "部门", "经理", "店长", "运营", "主管", "厂长"],
    },
    "compliance": {
        "health": ["病历", "患者", "健康", "体检", "医疗", "病人"],
        "minor": ["学生", "孩子", "未成年", "家长", "小孩"],
        "personal": ["手机", "电话", "身份证", "会员", "客户信息", "个人", "地址", "隐私"],
        "secret": ["合同", "机密", "图纸", "标书", "报价", "配方", "秘密"],
        "normal": ["一般", "普通", "没什么敏感", "不敏感", "经营"],
    },
    "budget": {
        "unknown": ["没想好", "不确定", "不知道", "看情况", "没概念"],
    },
    "timeline": {
        "m1": ["1个月", "一个月", "尽快", "马上", "越快越好", "下个月", "两周", "2周"],
        "m3": ["3个月", "三个月", "季度", "两个月", "2个月"],
        "m6": ["半年", "6个月", "六个月", "年底"],
        "plan": ["不着急", "规划", "先看看", "不急", "明年"],
    },
}
FLOW_KW = {
    "quote": ["询价", "报价"], "order": ["订单", "下单", "接单", "录入"], "plan": ["排程", "排产", "生产计划"],
    "qc": ["质检", "检验", "品质", "质量"], "stock": ["库存", "采购", "订货", "耗材", "药品"], "equip": ["设备", "维修", "保养"],
    "service": ["客服", "售后", "咨询", "沟通", "查件"], "store_ops": ["巡检", "门店运营", "督导"], "member": ["会员", "营销", "活动"],
    "review": ["评价", "差评", "点评", "外卖"], "shift": ["排班"], "training": ["培训", "新店", "新人"],
    "bid": ["投标", "标书", "方案"], "contract": ["合同"], "project": ["项目", "周报", "进度"],
    "knowledge": ["案例", "图纸", "资料"], "finance": ["对账", "结算", "报销", "工时", "医保", "收费"],
    "enroll": ["招生"], "timetable": ["排课", "课表"], "homework": ["作业", "批改"], "research": ["教研"],
    "parent": ["家长"], "renew": ["续费", "续班"], "dispatch": ["调度", "派车"], "track": ["运单", "查询", "跟踪"],
    "receipt": ["回单", "单据"], "appoint": ["预约", "随访", "复查"], "doc": ["病历", "文书", "文档"],
    "policy": ["制度", "内部问答", "手册"], "sales": ["销售", "跟进", "线索"], "report": ["报表", "汇总", "日报"],
}

ACK = {
    "industry": "好的，{v}。接下来的问题我会按这个行业来问。",
    "size": "明白，规模是{v}。这决定了智能体的使用量和推广范围。",
    "flows": "记下了：{v}。",
    "pains": "这几件事很适合先用 AI 试点：{v}。",
    "data": "数据情况：{v}。数据在哪里，决定了第一步做什么。",
    "it": "IT 情况：{v}。我会据此控制方案的技术难度。",
    "owner": "牵头人：{v}。试点能不能推下去，关键在牵头人。",
    "compliance": "敏感度：{v}。涉及敏感信息的方案会加上脱敏和本地部署选项。",
    "budget": "首期预算：{v}。价格区间会和它对照。",
    "timeline": "节奏：{v}。我来出报告。",
}


PAIN_IND = {  # 同一类耗时事项在不同行业的叫法
    "schedule": {"mfg": "排产、排程", "retail": "排班", "edu": "排课", "logi": "调度派车", "health": "排班与预约排期", "prof": "项目排期"},
    "inspect": {"mfg": "质检记录整理", "retail": "门店巡检记录整理", "logi": "车辆与货物检查记录"},
    "inventory": {"health": "药品耗材库存凭经验", "retail": "订货、库存凭经验"},
    "qa": {"retail": "重复回答顾客/店员的问题", "edu": "重复回答家长咨询", "health": "重复回答患者的非诊疗问题"},
    "entry": {"logi": "手工录入运单、回单", "mfg": "手工录入订单、单据"},
}


def pain_label(p, ind=None):
    return PAIN_IND.get(p, {}).get(ind, PAINS[p])


def _opts(key, ind):
    if key == "industry":
        return list(INDUSTRIES.items())
    if key == "size":
        return STORE_OPTS if ind == "retail" else SIZE_OPTS
    if key == "flows":
        return FLOWS.get(ind or "other", FLOWS["other"])
    if key == "pains":
        return [(p, pain_label(p, ind)) for p in PAIN_ORDER.get(ind or "other", PAIN_ORDER["other"])]
    if key == "data":
        order = ["excel", "erp", "im_work", "wechat", "paper", "docs", "crm", "pos", "none"]
        if ind == "retail":
            order = ["pos", "excel", "crm", "wechat", "im_work", "erp", "paper", "docs", "none"]
        if ind in ("prof", "edu"):
            order = ["docs", "excel", "wechat", "im_work", "crm", "erp", "paper", "pos", "none"]
        return [(d, DATA[d]) for d in order]
    return {"it": IT_OPTS, "owner": OWNER_OPTS, "compliance": COMP_OPTS, "budget": BUDGET_OPTS, "timeline": TIME_OPTS}[key]


QUESTION_ORDER = ["industry", "size", "flows", "pains", "data", "it", "owner", "compliance", "budget", "timeline"]
MULTI = {"flows": 3, "pains": 3, "data": 9, "compliance": 5}
CORE = {"industry", "size", "flows", "pains", "data"}  # 回答完这 5 问即可「直接出报告」


def asked_keys(ans: dict) -> list[str]:
    """Questions on this company's path (adaptive: a business under 10 people skips the IT question)."""
    keys = list(QUESTION_ORDER)
    if ans.get("size") == "xs":
        keys.remove("it")
    return keys


def question_text(key, ans):
    ind = ans.get("industry")
    name = ans.get("_company") or "贵公司"
    t = {
        "industry": f"您好，我是 AI 转型诊断顾问。今天大约 10 个问题、5 分钟左右，结束后马上给您一份诊断报告。先请教：{name}是做哪个行业的？",
        "size": "贵公司一共有多少家门店（大概多少员工也可以说一下）？" if ind == "retail" else "公司大概有多少员工？",
        "flows": {"mfg": "厂里从接单到发货，哪几个环节您最想先理顺？（可多选，最多 3 个）",
                  "retail": "门店经营里，哪几个环节您最想先理顺？（可多选，最多 3 个）",
                  "prof": "事务所的日常业务里，哪几个环节您最想先理顺？（可多选，最多 3 个）",
                  "edu": "从招生到上课，哪几个环节您最想先理顺？（可多选，最多 3 个）",
                  "logi": "从下单到结算，哪几个环节您最想先理顺？（可多选，最多 3 个）",
                  "health": "机构的非诊疗事务里，哪几个环节您最想先理顺？（只谈非诊疗环节，可多选，最多 3 个）",
                  }.get(ind, "公司日常业务里，哪几个环节您最想先理顺？（可多选，最多 3 个）"),
        "pains": "员工每天花时间多、又重复的事情是哪些？选 1–3 个，也可以直接描述，比如「每天在微信群里接单再抄到 Excel」。",
        "data": "这些工作相关的数据现在主要放在哪里？（可多选）",
        "it": "公司现在有没有人管 IT 或写程序？",
        "owner": "如果要做试点，打算由谁牵头负责？",
        "compliance": {"health": "机构会接触患者健康信息。除此之外，方案会碰到哪些敏感信息？（可多选，健康信息已默认勾选）",
                       "edu": "培训机构通常会接触学员（未成年人）信息。方案会碰到哪些敏感信息？（可多选）"}.get(
            ind, "这些数据里，有没有比较敏感的信息？（可多选）"),
        "budget": "首期愿意投入的预算大概在哪个范围？（只是用来匹配方案规模）",
        "timeline": "希望多快看到试点跑起来？",
    }
    return t[key]


def next_question(ans: dict):
    keys = asked_keys(ans)
    for i, k in enumerate(keys):
        if k not in ans:
            ind = ans.get("industry")
            pre = []
            if k == "compliance":
                pre = [c for c, cond in (("health", ind == "health"), ("minor", ind == "edu")) if cond]
            return {"key": k, "n": i + 1, "total": len(keys), "text": question_text(k, ans),
                    "options": [{"value": v, "label": lab} for v, lab in _opts(k, ind)],
                    "multi": MULTI.get(k, 1), "preselect": pre, "can_finish": CORE <= set(ans)}
    return None


# ---------------------------------------------------------------- 自由文本解析
CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn2num(s):
    """二十万 -> 20万, 十五人 -> 15人, 八万 -> 8万 (simple numbers up to 99, plus 百/千)."""
    def one(m):
        t = m.group(0)
        n, cur = 0, 0
        for ch in t:
            if ch in CN:
                cur = CN[ch]
            elif ch == "十":
                n += (cur or 1) * 10
                cur = 0
            elif ch == "百":
                n += (cur or 1) * 100
                cur = 0
            elif ch == "千":
                n += (cur or 1) * 1000
                cur = 0
        return str(n + cur)
    return re.sub(r"[零一二两三四五六七八九十百千]+(?=[万人名家个号w多余来])", one, s)


def _norm(s):
    return _cn2num(re.sub(r"\s+", "", (s or "").lower()))


def parse_answer(key: str, text: str, ans: dict) -> list[str]:
    """Map free text to option values with keyword rules. Returns [] when nothing is recognised."""
    t = _norm(text)
    ind = ans.get("industry")
    labels = {v: lab for v, lab in _opts(key, ind)}
    hits = [v for v, lab in labels.items() if _norm(lab) in t or t == _norm(v)]
    if key == "size":
        stores = re.search(r"(\d+)\s*(?:家|个门店|个店|间)", t)
        people = re.search(r"(\d+)\s*(?:人|名|个员工|号人)", t)
        if ind == "retail" and stores:
            n = int(stores.group(1))
            return ["xs" if n <= 3 else "s" if n <= 10 else "m" if n <= 30 else "l"]
        if people:
            n = int(people.group(1))
            return ["xs" if n < 10 else "s" if n <= 50 else "m" if n <= 200 else "l" if n <= 500 else "xl"]
        m = re.search(r"(\d+)", t)
        if m:
            n = int(m.group(1))
            if ind == "retail":
                return ["xs" if n <= 3 else "s" if n <= 10 else "m" if n <= 30 else "l"]
            return ["xs" if n < 10 else "s" if n <= 50 else "m" if n <= 200 else "l" if n <= 500 else "xl"]
        return hits[:1]
    if key == "budget":
        if any(k in t for k in KW["budget"]["unknown"]):
            return ["unknown"]
        m = re.findall(r"(\d+(?:\.\d+)?)\s*(万|w|千|k)?", t)
        if m:
            vals = [float(x) * (1 if u in ("万", "w") else 0.1 if u in ("千", "k") else (1 if float(x) < 1000 else 1 / 10000))
                    for x, u in m]
            v = max(vals)
            return ["b1" if v <= 5 else "b2" if v <= 15 else "b3" if v <= 40 else "b4"]
        return hits[:1]
    if key == "flows":
        for v, _ in _opts("flows", ind):
            if any(k in t for k in FLOW_KW.get(v, [])) and v not in hits:
                hits.append(v)
        return hits[:MULTI["flows"]]
    kws = KW.get(key, {})
    tt = t
    if key == "data":
        for k in KW["data"]["im_work"]:
            tt = tt.replace(k, "|")  # 企业微信 should not also count as 微信群
        for a_, b_ in (("收银系统", "收银"), ("会员系统", "会员"), ("图纸", "图档"), ("手写", "纸质手录")):
            t = t.replace(a_, b_)
            tt = tt.replace(a_, b_)
    for v, words in kws.items():
        if v in labels and v not in hits and any(w in (tt if key == "data" and v == "wechat" else t) for w in words):
            hits.append(v)
    if key in ("industry", "it", "owner", "timeline"):
        return hits[:1]
    if key == "data" and "none" in hits and len(hits) > 1:
        hits.remove("none")
    return hits[:MULTI.get(key, 1)]


def label(key, v, ind=None):
    return dict(_opts(key, ind)).get(v, v)


def labels(key, vs, ind=None):
    return [label(key, v, ind) for v in (vs if isinstance(vs, list) else [vs])]


def qj(items):
    """Join labels that themselves contain 、 : 「a」「b」."""
    return "".join(f"「{x}」" for x in items)


# ---------------------------------------------------------------- 默认值（「直接出报告」时未答的问题）
DEFAULTS = {"it": "none", "owner": "none", "budget": "unknown", "timeline": "m3", "compliance": ["normal"]}


def complete(ans: dict) -> tuple[dict, list[str]]:
    a = dict(ans)
    assumed = []
    for k in asked_keys(a):
        if k not in a:
            if k in CORE:
                raise ValueError(f"缺少必答问题：{k}")
            a[k] = copy.deepcopy(DEFAULTS[k])
            if k == "compliance" and a.get("industry") == "health":
                a[k] = ["health"]
            if k == "compliance" and a.get("industry") == "edu":
                a[k] = ["minor"]
            assumed.append(k)
    if a.get("size") == "xs" and "it" not in a:
        a["it"] = "none"
    return a, assumed


# ---------------------------------------------------------------- 五维成熟度
def _clip(x):
    return max(0.5, min(5.0, round(x * 2) / 2))


def maturity(a: dict, qn: dict) -> dict:
    data, ind = set(a["data"]), a["industry"]
    pains = set(a["pains"])
    dl = "、".join(labels("data", a["data"]))
    ev = {k: [] for k in ("data", "process", "people", "tools", "gov")}
    # 数据
    s = 1.5
    for d, w, why in (("erp", 1.5, "业务数据已在系统里结构化保存"), ("crm", 1.0, "客户/会员数据有系统沉淀"),
                      ("pos", 1.0, "收银/平台后台有可导出的交易数据"), ("excel", 0.5, "有 Excel 台账，可直接整理"),
                      ("docs", 0.5, "有电子文档，可做知识库")):
        if d in data:
            s += w
            ev["data"].append(f"+{w:g}：{why}")
    if "paper" in data:
        s -= 0.5
        ev["data"].append("−0.5：部分数据仍在纸质单据上，需先数字化")
    if "wechat" in data and not ({"erp", "crm"} & data):
        s -= 0.5
        ev["data"].append("−0.5：业务往来主要在微信群，信息分散难检索")
    if "none" in data:
        s = 0.5
        ev["data"] = ["数据基本没有沉淀"]
    ev["data"].insert(0, f"第 {qn['data']} 问：数据在 {dl}")
    d_score = _clip(s)
    # 流程
    s = 3.0
    manual = pains & {"entry", "reconcile", "schedule", "inspect", "inventory"}
    for p in sorted(manual):
        s -= 0.5
        ev["process"].append(f"−0.5：「{pain_label(p, ind)}」仍靠人工")
    if "erp" in data:
        s += 1.0
        ev["process"].append("+1：已有业务系统固化部分流程")
    if "im_work" in data:
        s += 0.5
        ev["process"].append("+0.5：使用企业微信/钉钉，审批与通知可线上流转")
    ev["process"].insert(0, f"第 {qn['pains']} 问：主要耗时在 {qj(labels('pains', a['pains'], ind))}")
    p_score = _clip(s)
    # 人员
    base = {"none": 1.0, "part": 2.0, "team": 3.0, "dev": 4.0}[a["it"]]
    ev["people"].append(f"{'第 ' + str(qn['it']) + ' 问' if 'it' in qn else '规模 10 人以下，按无专职 IT 计'}：{label('it', a['it'])}（基础分 {base:g}）")
    adj = {"boss": 0.5, "biz": 1.0, "it": 0.5, "none": -0.5}[a["owner"]]
    ev["people"].append(f"{adj:+g}：牵头人为「{label('owner', a['owner'])}」（第 {qn['owner']} 问）"
                        + ("，业务负责人牵头更利于落地" if a["owner"] == "biz" else "，尚无明确负责人" if a["owner"] == "none" else ""))
    pe_score = _clip(base + adj)
    # 工具
    s = 1.0
    for d, w, why in (("erp", 1.5, "ERP/业务系统"), ("im_work", 1.0, "企业微信/钉钉/飞书"), ("crm", 0.5, "CRM/会员系统"),
                      ("pos", 0.5, "收银/平台后台"), ("excel", 0.5, "Excel/WPS")):
        if d in data:
            s += w
            ev["tools"].append(f"+{w:g}：已在用 {why}")
    if not ev["tools"]:
        ev["tools"].append("尚未使用数字化办公工具")
    t_score = _clip(s)
    # 治理
    s = 1.5
    if a["owner"] != "none":
        s += 1.0
        ev["gov"].append("+1：已明确牵头人")
    else:
        ev["gov"].append("0：牵头人未定，需先指定负责人和复核人")
    if a["budget"] != "unknown":
        s += 0.5
        ev["gov"].append(f"+0.5：首期预算已有范围（{label('budget', a['budget'])}）")
    if a["it"] in ("team", "dev"):
        s += 0.5
        ev["gov"].append("+0.5：有 IT 团队可管理账号权限与数据")
    sens = set(a["compliance"]) - {"normal"}
    if sens:
        ev["gov"].append(f"提示：涉及{'、'.join(labels('compliance', sorted(sens)))}，需先建立数据分级与脱敏规则（不扣分，列入前提）")
    if a["timeline"] == "m1" and a["owner"] == "none":
        s -= 0.5
        ev["gov"].append("−0.5：希望 1 个月见到试点但尚未定人，节奏偏紧")
    g_score = _clip(s)

    dims = [
        {"key": "data", "name": "数据基础", "score": d_score, "evidence": ev["data"],
         "gap": "先把核心单据和台账集中到 Excel/系统，统一字段" if d_score < 3 else "数据可直接用于试点，注意统一口径"},
        {"key": "process", "name": "流程规范", "score": p_score, "evidence": ev["process"],
         "gap": "把要试点的流程写成步骤和规则（谁做、做什么、怎么判断）" if p_score < 3 else "流程较清晰，可直接嵌入智能体"},
        {"key": "people", "name": "人员与组织", "score": pe_score, "evidence": ev["people"],
         "gap": "指定 1 名业务牵头人 + 1 名复核人，外包方负责技术" if pe_score < 3 else "可由内部团队参与开发与运维"},
        {"key": "tools", "name": "工具与系统", "score": t_score, "evidence": ev["tools"],
         "gap": "建议先开通企业微信或钉钉作为智能体入口" if "im_work" not in data else "可用企业微信/钉钉作为智能体入口"},
        {"key": "gov", "name": "治理与合规", "score": g_score, "evidence": ev["gov"],
         "gap": "制定数据分级、人工复核和留痕规则" if g_score < 3.5 else "治理基础较好，补充 AI 使用规范即可"},
    ]
    avg = round(sum(x["score"] for x in dims) / 5, 1)
    level = "起步期" if avg < 1.8 else "探索期" if avg < 2.6 else "成长期" if avg < 3.4 else "深化期"
    return {"dims": dims, "avg": avg, "level": level}


# ---------------------------------------------------------------- 推荐打分
def score_template(t: dict, a: dict, qn: dict, rates: dict) -> tuple[float, list[str], list[str]]:
    ind = a["industry"]
    data, pains, flows = set(a["data"]), set(a["pains"]), set(a["flows"])
    why, gaps = [], []
    if ind in t["inds"]:
        s = 3.0
    elif "*" in t["inds"]:
        s = 1.0
    else:
        return -99, [], []
    hit_p = [p for p in t["pains"] if p in pains]
    s += 6 * len(hit_p[:2])
    order = list(a["pains"])
    if hit_p:  # 用户先说的耗时事项稍微优先
        s += {0: 1.0, 1: 0.5}.get(min(order.index(p) for p in hit_p), 0)
    for p in hit_p:
        why.append(f"您在第 {qn['pains']} 问提到「{pain_label(p, ind)}」占用时间多，这个智能体正对应这件事")
    flow_lab = dict(FLOWS.get(ind, FLOWS["other"]))
    hit_f = [f for f in t["flows"] if f in flows and f in flow_lab]
    s += 2 * len(hit_f[:2])
    if hit_f:
        why.append(f"它落在您想先理顺的环节「{'、'.join(flow_lab[f] for f in hit_f)}」（第 {qn['flows']} 问）")
    have = [d for d in t["data_any"] if d in data]
    if have:
        s += 2 + min(2, len(have) - 1)
        why.append(f"需要的数据您已具备：{'、'.join(DATA[d] for d in have)}（第 {qn['data']} 问）")
    else:
        s -= 1.5
        gaps.append(f"需要先准备：{'、'.join(DATA[d] for d in t['data_any'][:3])} 中至少一种")
    cap = IT_CAP[a["it"]]
    need = t["it_need"]
    diff = {0: "低", 1: "中", 2: "较高"}[need]
    if need > cap + 1:
        s -= 3
        gaps.append(f"技术难度{diff}，贵公司 IT 力量有限，需外包方全程负责开发与运维")
    elif need > cap:
        s -= 1
        why.append(f"技术难度{diff}，由外包方开发、贵公司 1 人配合即可")
    else:
        why.append(f"技术难度{diff}，与贵公司 IT 情况（{label('it', a['it'])}）匹配")
    est_lo = sum(t["effort"][r][0] * rates[r][0] for r in ROLES)
    bhi = BUDGET_HI[a["budget"]]
    if bhi is not None and est_lo > bhi:
        s -= 2
        gaps.append("单个智能体的费用下限已超出首期预算，可缩小试点范围")
    if a["timeline"] == "m1" and sum(t["effort"][r][1] for r in ROLES) > 30:
        s -= 1
    if not hit_p and not hit_f:
        s -= 4
    sens = set(a["compliance"]) & {"health", "minor", "personal", "secret"}
    if t["sensitive"] and sens:
        why.append(f"涉及{'、'.join(label('compliance', c) for c in sorted(sens))}：方案已加入脱敏、权限分级与本地部署选项")
    return s, why, gaps


def recommend(a: dict, qn: dict, rates: dict, k: int = 3) -> list[dict]:
    scored = []
    for t in TEMPLATES:
        s, why, gaps = score_template(t, a, qn, rates)
        if s > -50:
            scored.append((s, t, why, gaps))
    scored.sort(key=lambda x: -x[0])
    picked, used_pains, used_cats = [], [], set()
    pool = list(scored)
    while pool and len(picked) < k:
        best = None
        for item in pool:
            s, t = item[0], item[1]
            adj = s
            if t["cat"] in used_cats:
                adj -= 2
            covered = [p for p in t["pains"] if p in a["pains"] and used_pains.count(p) >= 1]
            adj -= 2.5 * len(covered)
            if best is None or adj > best[0]:
                best = (adj, item)
        _, item = best
        pool.remove(item)
        s, t, why, gaps = item
        picked.append({"template": t, "score": round(s, 1), "why": why, "gaps": gaps})
        used_cats.add(t["cat"])
        used_pains += [p for p in t["pains"] if p in a["pains"]]
    return picked


# ---------------------------------------------------------------- 价格
def _money(x):
    return f"¥{x:,.0f}"


def _r100(x):
    return int(round(x / 100.0) * 100)


def adjustments(t: dict, a: dict) -> list[dict]:
    data, out = set(a["data"]), []
    if "paper" in data and ("paper" in t["data_any"] or t["ocr"][1] > 0):
        out.append({"role": "data", "lo": 2, "hi": 3, "why": "数据有纸质单据：需先拍照/扫描样本并人工校对"})
    if "erp" in data and "erp" in t["data_any"]:
        out.append({"role": "dev", "lo": 2, "hi": 4, "why": "需对接现有 ERP/业务系统（接口或导入模板）"})
    if "none" in data:
        out.append({"role": "data", "lo": 3, "hi": 5, "why": "数据基本未沉淀：需先建立台账和样本"})
    if a["it"] == "none":
        out.append({"role": "impl", "lo": 2, "hi": 3, "why": "无专职 IT：增加使用培训和运维交接"})
    sens = set(a["compliance"]) & {"health", "minor", "personal", "secret"}
    if t["sensitive"] and sens:
        out.append({"role": "dev", "lo": 2, "hi": 3, "why": "敏感信息：脱敏、权限分级、本地或专属部署"})
    if a["size"] in ("l", "xl"):
        out.append({"role": "impl", "lo": 2, "hi": 4, "why": "规模较大：多部门/多门店推广培训"})
        out.append({"role": "pm", "lo": 1, "hi": 2, "why": "规模较大：多方需求协调"})
    return out


def price(t: dict, a: dict, st: dict) -> dict:
    rates = st["rates"]
    adj = adjustments(t, a)
    rows = []
    for r, lab in ROLES.items():
        lo, hi = t["effort"][r]
        extra = [x for x in adj if x["role"] == r]
        lo2 = lo + sum(x["lo"] for x in extra)
        hi2 = hi + sum(x["hi"] for x in extra)
        rl, rh = rates[r]
        rows.append({"role": r, "role_label": lab, "base_lo": lo, "base_hi": hi, "lo": lo2, "hi": hi2,
                     "rate_lo": rl, "rate_hi": rh, "cost_lo": lo2 * rl, "cost_hi": hi2 * rh,
                     "formula": f"{lab}：{lo2}–{hi2} 人日 × {_money(rl)}–{_money(rh)}/人日 = {_money(lo2 * rl)}–{_money(hi2 * rh)}"})
    days_lo = sum(x["lo"] for x in rows)
    days_hi = sum(x["hi"] for x in rows)
    sub_lo = sum(x["cost_lo"] for x in rows)
    sub_hi = sum(x["cost_hi"] for x in rows)
    p = st["reserve_pct"] / 100
    tot_lo, tot_hi = _r100(sub_lo * (1 + p)), _r100(sub_hi * (1 + p))
    # 月运行费用
    f = SIZE_FACTOR[a["size"]]
    c_lo, c_hi = max(1, round(t["calls"][0] * f)), max(1, round(t["calls"][1] * f))
    wd = st["workdays"]
    tok_lo = c_lo * t["tok"] * wd
    tok_hi = c_hi * t["tok"] * wd
    tp_lo, tp_hi = st["token_price"]
    m_lo = tok_lo / 1e6 * tp_lo
    m_hi = tok_hi / 1e6 * tp_hi
    run_lines = [f"模型调用：每天 {c_lo}–{c_hi} 次 × 每次约 {t['tok']:,} tokens × {wd} 个工作日 = "
                 f"{tok_lo / 1e4:,.1f}–{tok_hi / 1e4:,.1f} 万 tokens/月；× ¥{tp_lo:g}–{tp_hi:g}/百万 tokens = "
                 f"¥{m_lo:,.0f}–{m_hi:,.0f}/月"]
    if t["ocr"][1] > 0:
        o_lo, o_hi = max(1, round(t["ocr"][0] * f)), max(1, round(t["ocr"][1] * f))
        op_lo, op_hi = st["ocr_price"]
        ocr_lo, ocr_hi = o_lo * wd * op_lo, o_hi * wd * op_hi
        m_lo += ocr_lo
        m_hi += ocr_hi
        run_lines.append(f"OCR 识别：每天 {o_lo}–{o_hi} 页 × {wd} 天 × ¥{op_lo:g}–{op_hi:g}/页 = ¥{ocr_lo:,.0f}–{ocr_hi:,.0f}/月")
    return {"rows": rows, "adjust": adj, "days_lo": days_lo, "days_hi": days_hi, "sub_lo": sub_lo, "sub_hi": sub_hi,
            "reserve_pct": st["reserve_pct"], "total_lo": tot_lo, "total_hi": tot_hi,
            "total_line": f"合计：{_money(sub_lo)}–{_money(sub_hi)} × (1 + {st['reserve_pct']:g}% 需求变更与风险预留) ≈ "
                          f"{_money(tot_lo)}–{_money(tot_hi)}（取整到百元）",
            "run_lo": max(1, math.floor(m_lo)), "run_hi": math.ceil(m_hi), "run_lines": run_lines,
            "calls": [c_lo, c_hi],
            "mid": _r100(sum((x["lo"] + x["hi"]) / 2 * (x["rate_lo"] + x["rate_hi"]) / 2 for x in rows) * (1 + p))}


# ---------------------------------------------------------------- 路线图
def roadmap(recs: list[dict], a: dict) -> dict:
    stagger = {"dev": 2, "team": 2, "part": 3, "none": 4}[a["it"]]
    if a["timeline"] == "plan":
        stagger = max(stagger, 4)
    bars = []
    for i, r in enumerate(recs):
        s0 = i * stagger
        pilot = 4 if r["price"]["days_hi"] > 40 else 3
        ph = [{"name": "需求与数据准备", "start": s0, "dur": 1},
              {"name": "MVP 开发与演示", "start": s0 + 1, "dur": 1},
              {"name": "试点运行（人工复核）", "start": s0 + 2, "dur": pilot},
              {"name": "优化与推广", "start": s0 + 2 + pilot, "dur": 2}]
        r["phases"] = ph
        r["mvp_week"] = s0 + 2
        r["weeks"] = 4 + pilot
        bars.append({"rank": r["rank"], "name": r["name"], "phases": ph, "mvp_week": s0 + 2})
    total = max(p["start"] + p["dur"] for b in bars for p in b["phases"])
    return {"weeks": total, "stagger": stagger, "bars": bars}


# ---------------------------------------------------------------- 报告组装
def _qnums(a):
    return {k: i + 1 for i, k in enumerate(asked_keys(a))}


def build_report(answers: dict, settings: dict | None = None, meta: dict | None = None) -> dict:
    t0 = time.perf_counter()
    st = copy.deepcopy(DEFAULT_SETTINGS)
    if settings:
        st.update({k: v for k, v in settings.items() if k in st})
    meta = meta or {}
    a, assumed = complete(answers)
    ind = a["industry"]
    qn = _qnums(a)
    mat = maturity(a, qn)
    picks = recommend(a, qn, st["rates"])
    recs = []
    for i, p in enumerate(picks):
        t = p["template"]
        pr = price(t, a, st)
        recs.append({
            "rank": i + 1, "id": t["id"], "name": t["name"], "cat": t["cat"], "score": p["score"],
            "why": p["why"], "gaps": p["gaps"], "solves": t["tools"], "tools": t["cat"], "connects": t["connects"],
            "review": t["review"], "mvp": t["mvp"], "risks": t["risks"], "prereq": t["prereq"] + p["gaps"],
            "checks": t["checks"], "price": pr,
        })
    road = roadmap(recs, a)
    all_lo = sum(r["price"]["total_lo"] for r in recs)
    all_hi = sum(r["price"]["total_hi"] for r in recs)
    run_lo = sum(r["price"]["run_lo"] for r in recs) + st["hosting"][0]
    run_hi = sum(r["price"]["run_hi"] for r in recs) + st["hosting"][1]
    b = a["budget"]
    if b == "unknown":
        bnote = f"您尚未确定预算。建议先做试点 1（{_money(recs[0]['price']['total_lo'])}–{_money(recs[0]['price']['total_hi'])}），试点验证后再决定后续两个。"
    else:
        hi = BUDGET_HI[b]
        f = recs[0]["price"]
        fit1 = "在预算范围内" if f["total_hi"] <= hi else "上限超出预算，可缩小试点范围或分两期" if f["total_lo"] <= hi else "超出预算，建议缩小范围"
        fitall = "三个合计在预算范围内" if all_hi <= hi else "三个合计超出首期预算，建议分期：先做试点 1，其余视试点结果再定"
        bnote = f"首期预算「{label('budget', b)}」：试点 1 区间 {_money(f['total_lo'])}–{_money(f['total_hi'])}，{fit1}；{fitall}。"
    sens = sorted(set(a["compliance"]) - {"normal"})
    risks = [
        "大模型可能给出不准确或编造的内容：所有对外输出和关键决策都设置了人工复核环节，复核人和时点写在每个建议里",
        "数据质量决定效果：试点前先抽样检查数据，发现问题先修数据再上线",
        "员工使用习惯：试点期由牵头人每周收集反馈，按反馈迭代，不强推",
        "供应商锁定：要求外包方交付源代码、提示词和知识库数据的导出能力",
    ]
    if sens:
        risks.insert(1, f"敏感信息（{'、'.join(labels('compliance', sens))}）：遵守《个人信息保护法》等规定，只收集必要信息、脱敏后再调用云端模型，或选择本地部署")
    if ind == "health":
        risks.insert(0, "本报告所有方案均为非诊疗用途，不提供诊断、治疗或用药建议；涉及医疗判断一律由执业医护人员负责")
    if ind == "edu":
        risks.insert(0, "不对学习效果、提分等作任何承诺；涉及未成年人信息需取得监护人同意")
    owner_lab = label("owner", a["owner"])
    nexts = [
        f"指定试点 1「{recs[0]['name']}」的业务牵头人（当前：{owner_lab}）和每日复核人",
        "按各建议「前提」一栏准备数据样本：" + "；".join(recs[0]["prereq"][:2]),
        "约外包方/内部团队开 1 次 2 小时需求会，确认 MVP 范围和复核流程",
        f"第 {recs[0]['mvp_week']} 周末组织 MVP 演示，按「试点验证指标」开始记录（数值由企业自行测量）",
        "试点结束后召开复盘会，根据自测结果决定是否推广及是否启动试点 2、3",
    ]
    if a["owner"] == "none":
        nexts[0] = f"先确定牵头人（建议业务部门负责人）和复核人，再启动试点 1「{recs[0]['name']}」"
    summary = (f"{meta.get('company') or '贵公司'}属于{INDUSTRIES[ind]}行业，规模{label('size', a['size'], ind)}，"
               f"目前 AI 应用成熟度为「{mat['level']}」（五维平均 {mat['avg']:g}/5）。"
               f"相对强项是{max(mat['dims'], key=lambda d: d['score'])['name']}，"
               f"短板是{min(mat['dims'], key=lambda d: d['score'])['name']}。"
               f"主要耗时在{qj(labels('pains', a['pains'], ind))}，数据主要在{qj(labels('data', a['data']))}。"
               f"建议从「{recs[0]['name']}」起步：两周内做出可演示的 MVP，在人工复核下试点，再决定是否推广。")
    findings = [
        f"可以先做的：{qj(pain_label(p, ind) for p in a['pains'])}，都属于规则清楚、可以人工复核的事务性工作，适合作为首批试点。",
        f"数据：{mat['dims'][0]['gap']}。",
        f"组织：{mat['dims'][2]['gap']}。",
        f"治理：{mat['dims'][4]['gap']}。",
    ]
    if assumed:
        findings.append("以下问题未回答，按保守假设处理：" + "、".join(
            {"it": "IT 情况（按无专职 IT）", "owner": "牵头人（按未定）", "budget": "预算（按未定）",
             "timeline": "节奏（按 3 个月）", "compliance": "敏感度（按行业默认）"}[k] for k in assumed))
    profile = {
        "industry": INDUSTRIES[ind], "size": label("size", a["size"], ind), "flows": labels("flows", a["flows"], ind),
        "pains": labels("pains", a["pains"], ind), "data": labels("data", a["data"]), "it": label("it", a["it"]),
        "owner": owner_lab, "compliance": labels("compliance", a["compliance"]), "budget": label("budget", a["budget"]),
        "timeline": label("timeline", a["timeline"]),
    }
    report = {
        "company": meta.get("company") or "未命名企业", "fictional": bool(meta.get("fictional")),
        "industry": ind, "industry_label": INDUSTRIES[ind], "profile": profile, "assumed": assumed,
        "question_count": int(meta.get("question_count") or sum(1 for k in asked_keys(a) if k in answers)),
        "question_total": len(asked_keys(a)), "duration_sec": meta.get("duration_sec"),
        "created_at": meta.get("created_at") or time.strftime("%Y-%m-%d %H:%M"),
        "summary": summary, "findings": findings, "maturity": mat, "recs": recs, "roadmap": road,
        "pricing": {"rates": {r: st["rates"][r] for r in ROLES}, "role_labels": ROLES, "rate_label": st["rate_label"],
                    "token_price": st["token_price"], "ocr_price": st["ocr_price"], "hosting": st["hosting"],
                    "workdays": st["workdays"], "reserve_pct": st["reserve_pct"],
                    "all_lo": all_lo, "all_hi": all_hi, "run_lo": run_lo, "run_hi": run_hi, "budget_note": bnote,
                    "first_lo": recs[0]["price"]["total_lo"], "first_hi": recs[0]["price"]["total_hi"]},
        "risks": risks, "next_steps": nexts,
        "disclaimer": [
            "本报告不承诺任何收益、效率提升或成本节省数字。是否值得推广，以企业在试点中自行测量的结果为准。",
            "价格区间 = 各角色人日 × 参考单价 + 预留，单价为本工具内置的参考假设（可在设置中修改），正式报价以供应商书面报价为准。",
            "模型调用费按公开单价量级和用量假设估算，实际以所选服务商账单为准。",
            "所有方案都保留人工复核环节；智能体输出仅供参考，不替代员工的专业判断。",
        ],
        "transcript": meta.get("transcript") or [],
        "answers": {k: v for k, v in answers.items() if not k.startswith("_")},
    }
    report = guard.sanitize(report)
    report["red_line"] = {"hits": len(guard.scan(report)), "checked_by": "guard.py 收益承诺 + 广告法极限用语过滤"}
    report["engine_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return report


def ai_parse_answer(key: str, text: str, ans: dict) -> list[str]:
    """规则没对上选项时，让大模型把客户的原话归到选项上（只能从给定选项里选）。"""
    from saig import llm
    if not llm.enabled() or not text.strip():
        return []
    opts = _opts(key, ans.get("industry"))
    data = llm.chat_json([
        {"role": "system", "content": "你是企业 AI 转型诊断顾问，正在电话访谈。把客户的回答归到下面的选项上，"
                                      f"最多选 {MULTI.get(key, 1)} 个，完全对不上就返回空数组。只输出 JSON：{{\"values\": [\"选项值\"]}}\n"
                                      f"问题：{question_text(key, ans)}\n选项（值: 含义）：\n" + "\n".join(f"{v}: {lab}" for v, lab in opts)},
        {"role": "user", "content": text[:300]}], temperature=0, max_tokens=120, order="31", purpose="理解回答")
    vals = data.get("values") if isinstance(data, dict) else None
    ok = {v for v, _ in opts}
    return [v for v in (vals or []) if v in ok][:MULTI.get(key, 1)]


def polish(report: dict) -> dict:
    """大模型写诊断总结和每个推荐方案的「为什么适合您」：只能用报告里已有的事实和数字，收益承诺和极限词由 guard 拦截。"""
    from saig import llm
    if not llm.enabled():
        report["engine"] = "离线引擎"
        return report
    facts = {"公司": report.get("company"), "行业": report.get("industry_label"), "规模与现状": report.get("profile"),
             "成熟度": report.get("maturity", {}).get("level") if isinstance(report.get("maturity"), dict) else None,
             "原始总结": report["summary"], "访谈记录": [t.get("a") for t in report.get("transcript") or []],
             "推荐": [{"rank": r["rank"], "name": r["name"], "why": r["why"], "solves": r["solves"], "mvp": r["mvp"]}
                    for r in report["recs"]]}
    evidence = json.dumps(facts, ensure_ascii=False) + json.dumps(report.get("pricing", {}), ensure_ascii=False)
    data = llm.chat_json([
        {"role": "system", "content": "你是资深企业 AI 转型顾问，为客户写诊断报告。只能使用给定资料里的事实和数字，"
                                      "不得承诺任何收益、效率提升百分比或成本节省，不用“最”“第一”“保证”等词。输出 JSON："
                                      "{\"summary\": \"给老板看的诊断总结，200字内，先结论后建议\", "
                                      "\"fit\": {\"1\": \"第1个推荐为什么适合这家公司，结合访谈原话，60字内\", \"2\": \"…\", \"3\": \"…\"}}"},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}], temperature=0.4, max_tokens=900,
        order="31", purpose="写诊断报告")
    used = False
    if isinstance(data, dict):
        sm = str(data.get("summary") or "").strip()
        if sm and not guard.check(sm) and llm.numbers_supported(sm, evidence):
            report["summary_rule"], report["summary"], used = report["summary"], sm, True
        fit = data.get("fit") if isinstance(data.get("fit"), dict) else {}
        for r in report["recs"]:
            f = str(fit.get(str(r["rank"])) or "").strip()
            if f and not guard.check(f) and llm.numbers_supported(f, evidence):
                r["fit_ai"] = f
                used = True
    report["engine"] = f"大模型：{llm.status()['model']}（总结与适配说明；评分、方案与报价由规则计算）" if used else "离线引擎"
    return report
