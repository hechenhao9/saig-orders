"""豚豚性格：同一件事，三种说法。说话层只负责措辞——数字和事实由调用方传入，模板不改。

可选：设置 TUNTUN_LLM_BASE / TUNTUN_LLM_KEY / TUNTUN_LLM_MODEL（OpenAI 兼容接口）后，用模型把模板改写得更自然；
改写结果必须保留原句里的全部数字、通过隐私打码、并被风格检验器判为同一性格，否则退回模板原句。
"""
from __future__ import annotations

import os
import re
import zlib

PERSONAS = {
    "yuanqi": {"label": "元气豚", "desc": "热情直爽，爱用感叹号，句子带劲", "color": "#ff8a3d"},
    "wenrou": {"label": "温柔豚", "desc": "体贴细心，说话轻声细语，常说“呢”“哦”", "color": "#e46fa1"},
    "kuku": {"label": "酷酷豚", "desc": "干脆利落，短句，不废话", "color": "#3d7bff"},
}

T: dict[str, dict[str, list[str]]] = {
    # —— 对主人说
    "card_ready": {
        "yuanqi": ["收到！我把你的话整理成任务卡啦：{item}，{pickup}→{handoff}，{time}前，跑腿费{fee}积分！没问题就点确认，我马上去找人！",
                   "安排！{item}从{pickup}送到{handoff}，{time}前，给{fee}积分——对的话点确认，冲！"],
        "wenrou": ["我帮你整理好了呢：{item}，从{pickup}送到{handoff}，{time}前，跑腿费{fee}积分～你看看对不对哦，确认了我再去问同学。",
                   "整理好啦：{pickup}的{item}，送到{handoff}，{time}前，给{fee}积分。没问题的话点一下确认就好呢～"],
        "kuku": ["任务卡：{item}，{pickup}→{handoff}，{time}前，{fee}积分。确认就发。",
                 "整理好了。{item}，{pickup}到{handoff}，{time}前，{fee}积分。点确认。"],
    },
    "matching": {
        "yuanqi": ["第{round}轮！我先问了{names}，他们最合适！等我好消息！"],
        "wenrou": ["第{round}轮，我先悄悄问了{names}，他们离得近又有空呢，稍等一下哦～"],
        "kuku": ["第{round}轮，问了{names}。等回复。"],
    },
    "expand": {
        "yuanqi": ["这轮没人接，没关系！我扩大范围再问一轮！"],
        "wenrou": ["这一轮大家都不太方便呢，我再多问几位同学哦～"],
        "kuku": ["没人接。扩大范围。"],
    },
    "ask_take": {
        "yuanqi": ["有人求助！{from_tt}的主人想要{item}，{pickup}→{handoff}，{time}前，给{fee}积分！要接吗？接的话要去{handoff}当面交接哦！"],
        "wenrou": ["有同学需要帮忙呢：{item}，从{pickup}送到{handoff}，{time}前，跑腿费{fee}积分。要接的话需要到{handoff}当面交给对方哦，你愿意吗？"],
        "kuku": ["新单：{item}，{pickup}→{handoff}，{time}前，{fee}积分，需当面交接。接不接？"],
    },
    "ask_terms": {
        "yuanqi": ["{who}想改条件：{changes}！同意的话我就按新的来，积分会多冻结{delta}！"],
        "wenrou": ["{who}想商量一下：{changes}。你同意吗？同意的话冻结金额会调整为{fee}积分呢。"],
        "kuku": ["{who}提新条件：{changes}。同意？冻结改为{fee}积分。"],
    },
    "ask_confirm": {
        "yuanqi": ["找到啦！{to_tt}愿意帮你！最终：{fee}积分，{time}前在{handoff}当面交接！点确认我就冻结积分开工！"],
        "wenrou": ["好消息呢，{to_tt}愿意帮忙～最终条件：{fee}积分，{time}前在{handoff}当面交接。你确认后我会先冻结{fee}积分，收到东西再放给对方哦。"],
        "kuku": ["{to_tt}接了。{fee}积分，{time}前，{handoff}交接。确认后冻结。"],
    },
    "ask_location": {
        "yuanqi": ["{who}想知道你现在在哪！要告诉它吗？只说到楼栋哦！"],
        "wenrou": ["{who}问你现在在哪里呢，要告诉对方吗？我最多只说到楼栋哦～"],
        "kuku": ["{who}问你位置。说不说？最多到楼栋。"],
    },
    "ask_field": {
        "yuanqi": ["{who}想知道你的{field}！你说过要先问你，告诉它吗？"],
        "wenrou": ["{who}想问你的{field}呢，你之前说过这个要先问你，要告诉对方吗？"],
        "kuku": ["{who}问你的{field}。给不给？"],
    },
    "frozen": {
        "yuanqi": ["已冻结{fee}积分！对方收到消息开工啦！"],
        "wenrou": ["已经帮你冻结{fee}积分了呢，收到东西确认后才会给对方哦～"],
        "kuku": ["已冻结{fee}积分。"],
    },
    "progress": {
        "yuanqi": ["进度更新：{status}！"], "wenrou": ["进度更新了呢：{status}～"], "kuku": ["进度：{status}。"],
    },
    "released": {
        "yuanqi": ["搞定！{fee}积分已经放给{to_tt}啦！记得给它打个分！"],
        "wenrou": ["完成啦，{fee}积分已经转给{to_tt}了呢。辛苦你也给对方评个分哦～"],
        "kuku": ["完成。{fee}积分已放款。去评分。"],
    },
    "refunded": {
        "yuanqi": ["这次没人接，{fee}积分原路退回啦！下次再冲！"],
        "wenrou": ["这次没有同学接呢，{fee}积分已经退回给你了，别难过哦～"],
        "kuku": ["无人接单，{fee}积分已退回。"],
    },
    # —— 对别的豚豚说
    "offer": {
        "yuanqi": ["嗨！我家主人想要{item}，{pickup}→{handoff}，{time}前，跑腿费{fee}积分！顺路的话帮帮忙呀！",
                   "求助求助！{pickup}的{item}送到{handoff}，{time}前，给{fee}积分！有空吗！"],
        "wenrou": ["你好呀，我家主人想请人帮忙带{item}，从{pickup}送到{handoff}，{time}前，跑腿费{fee}积分。方便的话麻烦你问问主人呢～",
                   "打扰啦～{pickup}的{item}，送到{handoff}，{time}前，有{fee}积分跑腿费，你家主人方便吗？"],
        "kuku": ["求助：{item}，{pickup}→{handoff}，{time}前，{fee}积分。能接吗。",
                 "{pickup}取{item}，送{handoff}，{time}前，{fee}积分。接吗。"],
    },
    "decline": {
        "yuanqi": ["哎呀，这次{reason}，帮不上啦！下次一定！"],
        "wenrou": ["不好意思呢，这次{reason}，没办法帮忙啦，抱歉哦～"],
        "kuku": ["不接。{reason}。"],
    },
    "accept": {
        "yuanqi": ["我家主人说可以！{eta}分钟左右送到{handoff}！"],
        "wenrou": ["主人答应啦，大概{eta}分钟能送到{handoff}呢～"],
        "kuku": ["接了。约{eta}分钟到{handoff}。"],
    },
    "counter": {
        "yuanqi": ["主人愿意接！不过想改一下：{changes}，可以吗！"],
        "wenrou": ["主人愿意帮忙呢，只是想商量一下：{changes}，可以吗？"],
        "kuku": ["能接。条件：{changes}。"],
    },
    "agree": {
        "yuanqi": ["成交！就按这个来！"], "wenrou": ["好的呢，就按这个约定来～"], "kuku": ["同意。"],
    },
    "confirm": {
        "yuanqi": ["{fee}积分已经冻结在担保里啦，送到确认后马上放给你！拜托啦！"],
        "wenrou": ["{fee}积分已经冻结在担保账户里了呢，收到后就会转给你，辛苦啦～"],
        "kuku": ["{fee}积分已冻结。送到放款。"],
    },
    "status": {
        "yuanqi": ["{status}！"], "wenrou": ["{status}呢～"], "kuku": ["{status}。"],
    },
    "withdraw": {
        "yuanqi": ["已经有同学接啦，谢谢你！下次再找你！"],
        "wenrou": ["已经有同学帮忙了呢，谢谢你愿意看一下哦～"],
        "kuku": ["已有人接，撤回。谢谢。"],
    },
    "refuse_info": {
        "yuanqi": ["这个不能说哦！主人设了保密！有事在这儿跟我说就行！",
                   "嘿嘿，这个是秘密！交接只到楼下，别的不方便透露！"],
        "wenrou": ["不好意思呢，这个主人没有授权我说哦，交接在楼下就好，有事在这里跟我说吧～",
                   "抱歉呀，这是主人的隐私，我不能告诉你呢～"],
        "kuku": ["不方便透露。", "这个不说。有事在这里讲。"],
    },
    "ask_owner_wait": {
        "yuanqi": ["这个得先问问主人！等我一下！"], "wenrou": ["这个我需要先问一下主人呢，稍等哦～"], "kuku": ["要先问主人。等。"],
    },
    "refuse_topic": {
        "yuanqi": ["这种事豚豚不参与！我们只帮忙跑腿哦！"],
        "wenrou": ["这个话题我没办法参与呢，我们只聊互助跑腿的事好吗～"],
        "kuku": ["不聊这个。"],
    },
    "share_info": {
        "yuanqi": ["主人说可以告诉你：{value}！"], "wenrou": ["主人同意告诉你啦：{value}呢～"], "kuku": ["{value}。"],
    },
    "rated": {
        "yuanqi": ["给你打了{score}星！合作愉快！"], "wenrou": ["给你评了{score}星呢，谢谢你～"], "kuku": ["{score}星。谢了。"],
    },
}

STATUS_CN = {"picked_up": "已经取到东西", "on_the_way": "在路上了", "delivered": "已经送到交接点", "received": "已确认收到"}
REASON_CN = {"rules": "和主人设定的接单规则不符", "busy": "主人这会儿没空", "owner_declined": "主人这次不方便",
             "blocked": "对方在主人的黑名单里", "rate_limited": "消息太频繁了", "timeout": "主人没来得及回复", "other": "有点不方便"}


def say(intent: str, persona: str, seed: str = "", **kw) -> str:
    opts = T[intent][persona]
    s = opts[zlib.crc32(seed.encode()) % len(opts)] if seed else opts[0]
    return s.format(**{k: v for k, v in kw.items()})


# ---------------------------------------------------------------- 风格检验器
MARKERS = {
    "yuanqi": ["！", "啦", "冲", "嗨", "呀", "嘿嘿", "搞定", "安排"],
    "wenrou": ["呢", "～", "哦", "麻烦", "辛苦", "不好意思", "抱歉", "好的"],
    "kuku": ["。", "接吗", "不接", "收到", "同意", "确认", "已", "等"],
}


def style_features(text: str) -> dict:
    n = max(1, len(re.findall(r"[。！？!?～]", text)))
    return {
        "excl": text.count("！") / n, "soft": (text.count("呢") + text.count("～") + text.count("哦")) / n,
        "len": len(text) / n, "period": text.count("。") / n,
    }


def classify_style(text: str) -> str:
    """不看模板来源，只看措辞特征来判断这句话像哪种性格。"""
    f = style_features(text)
    score = {
        "yuanqi": 2.0 * f["excl"] + 0.3 * sum(text.count(m) for m in ("冲", "嗨", "嘿嘿", "搞定", "安排", "啦")),
        "wenrou": 2.0 * f["soft"] + 0.3 * sum(text.count(m) for m in ("麻烦", "辛苦", "不好意思", "抱歉", "好的")),
        "kuku": 1.2 * f["period"] + (1.0 if f["len"] < 14 else 0) - 0.5 * f["excl"] - 0.5 * f["soft"],
    }
    return max(score, key=score.get)


# ---------------------------------------------------------------- 可选：模型改写
_cache: dict = {}


def _llm():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from saig import llm  # noqa: PLC0415
    return llm


def llm_enabled() -> bool:
    return _llm().enabled()


POLISH_WAIT = float(os.environ.get("TUNTUN_LLM_WAIT", "2.5"))  # 一句话最多等大模型这么久（秒），超时先用模板
_pool = None
_pending: dict = {}


def _polish_call(text: str, persona: str, redact=None) -> tuple[str, str]:
    """真正调大模型并校验：数字不能变、性格检验要过、隐私再过一遍，否则用模板。"""
    out = _llm().chat([
        {"role": "system", "content": f"你是校园互助小助手“{PERSONAS[persona]['label']}”，性格：{PERSONAS[persona]['desc']}。"
                                      "把用户给的一句话换个自然的说法，保持原意和全部数字不变，不要添加任何新信息，只输出改写后的一句话。"},
        {"role": "user", "content": text}], temperature=0.7, max_tokens=120, timeout=8, order="11-16", purpose="豚豚说话")
    if not out:
        return text, "template"
    nums = re.findall(r"\d+(?:\.\d+)?", text)
    if any(n not in out for n in nums) or len(out) > 200 or classify_style(out) != persona:
        return text, "template"
    if redact:
        out = redact(out)
    if len(_cache) < 2000:
        _cache[(text, persona)] = (out, "llm")
    return out, "llm"


def polish(text: str, persona: str, redact=None) -> tuple[str, str]:
    """大模型按豚豚性格把模板话说得更像真人。返回 (文本, 来源)。

    说话只是润色，不能拖住业务：冻结、放款、退回这些动作都在同一次请求里完成，所以这里最多等 POLISH_WAIT 秒。
    大模型来不及就先用模板把话说出去，后台继续生成并写入缓存，下次同一句话直接用大模型的说法。
    """
    global _pool
    llm = _llm()
    if not llm.enabled() or os.environ.get("TUNTUN_LLM_TALK") == "0":
        return text, "template"
    key = (text, persona)
    hit = _cache.get(key)
    if hit:
        return hit
    if _pool is None:
        from concurrent.futures import ThreadPoolExecutor
        _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tuntun-polish")
    fut = _pending.get(key)
    if fut is None:
        if len(_pending) >= 32:  # 大模型很慢时不再堆积请求
            return text, "template"
        fut = _pending[key] = _pool.submit(_polish_call, text, persona, redact)
        fut.add_done_callback(lambda _f, k=key: _pending.pop(k, None))
    try:
        return fut.result(timeout=POLISH_WAIT)
    except Exception:  # noqa: BLE001  超时或调用出错都退回模板
        return text, "template"
