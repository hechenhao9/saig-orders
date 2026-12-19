"""红线过滤：报告里不得出现收益承诺（提效 x%、节省 x 万、ROI、保证回本……）和广告法极限用语。

check(text) -> 违规列表；clean(text) -> 把违规句子替换为中性说法。
所有生成文字（含可选大模型润色）在落盘前都过一遍；大模型文字一旦命中就整段丢弃，回到离线引擎原文。
"""
from __future__ import annotations

import re

NUM = r"[0-9０-９一二三四五六七八九十百千万两半]+(?:\.[0-9]+)?"
BENEFIT = r"(?:提升|提高|增加|增长|降低|减少|节省|节约|省下|省去|缩短|压缩|提效|增收|降本|翻番|翻倍|多赚|少花|释放|回收)"
UNIT = r"(?:%|％|个百分点|倍|成|万元|万|元|小时|天|人|个工时|工时|分钟)"

PATTERNS = [
    ("收益数字承诺", re.compile(BENEFIT + r"[^。；;，,\n]{0,10}?" + NUM + r"\s*" + UNIT)),
    ("收益数字承诺", re.compile(NUM + r"\s*(?:%|％|倍)\s*的?(?:效率|产能|收入|营收|利润|销量|转化|成本|人力|时间)")),
    ("收益数字承诺", re.compile(r"(?:效率|产能|收入|营收|利润|销量|转化率?|成本|人力|人工)[^。；;，,\n]{0,6}?(?:提升|提高|增加|降低|减少|节省)[^。；;，,\n]{0,4}?" + NUM)),
    ("投资回报承诺", re.compile(r"ROI|投资回报率|回报率|回本|收回成本|回收期|净收益|年化收益", re.I)),
    ("效果保证", re.compile(r"(?<![不未])(?:保证|确保|承诺|一定能|必然|必将|稳赚|包你)[^。；;\n]{0,8}?(?:收益|效果|效率|节省|回报|增长|提升|赚|盈利|见效|提分)")),
    ("广告法极限用语", re.compile(r"最(?!终|近|后|新版本)|第一(?![周阶次步])|顶级|顶尖|100%|１００％|绝对|唯一|首个|首选|极致|国家级|万能|全网|独家")),
]

NEUTRAL = "（此处原有收益类表述，已按红线删除；实际效果以企业试点自行测量为准）"


def check(text: str) -> list[dict]:
    out = []
    for kind, pat in PATTERNS:
        for m in pat.finditer(text or ""):
            out.append({"kind": kind, "text": m.group(0), "pos": m.start()})
    return out


def clean(text: str) -> str:
    """Replace any sentence that contains a violation with a neutral phrase."""
    if not check(text):
        return text
    parts = re.split(r"(?<=[。！？!?；;\n])", text)
    return "".join(NEUTRAL if check(p) else p for p in parts)


def walk(obj, path="$"):
    """Yield (path, string) for every string inside a nested report structure."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from walk(v, f"{path}[{i}]")


def scan(obj, skip_keys=("answers", "transcript", "raw")) -> list[dict]:
    """All violations in generated report fields (the user's own words in the transcript are not ours)."""
    hits = []
    for p, s in walk(obj):
        if any(f".{k}" in p for k in skip_keys):
            continue
        for h in check(s):
            hits.append({**h, "path": p})
    return hits


def sanitize(obj, skip_keys=("answers", "transcript", "raw")):
    if isinstance(obj, str):
        return clean(obj)
    if isinstance(obj, dict):
        return {k: (v if k in skip_keys else sanitize(v, skip_keys)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize(v, skip_keys) for v in obj]
    return obj
