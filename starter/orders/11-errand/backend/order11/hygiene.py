"""会显示给别人看的文字，统一在这里过一遍：不许带联系方式，不许超长。

互助单里的每一段自由文字（要带什么、备注、称呼、豚豚说的话、评价）都会原样出现在对方主人的屏幕上。
放任不管，它就成了绕开平台私下联系、或者给对方塞一段“指令”的通道。

这是一道黑名单，拦的是常见写法：全角字符、夹在数字中间的空格和横线、常见的谐音写法都会先归一再判。
它拦不住存心换着花样写的人，所以另有两条不靠它的规矩：交接地点只能是楼栋大厅（不是自由文字），
对方填的文字永远不会交给本方的大模型。
"""

from __future__ import annotations

import re
import unicodedata

CONTACT_WORDS = (
    "微信", "薇信", "威信", "v信", "vx", "wx", "wechat", "weixin",
    "电话", "手机", "call我", "打我", "qq", "扣扣", "企鹅号",
    "学号", "寝室号", "房间号", "门牌", "@", "加我", "私聊",
)  # fmt: skip
_SEPARATORS = re.compile(r"[\s\-—_.·,，、/\\()（）]+")
_DIGITS = re.compile(r"[0-9]{5,}")
_ROOM = re.compile(r"[东西南北]?\d+舍\d{3}|\d{3,4}(室|寝|宿舍|房|号房)")


class Unclean(ValueError):
    """这段文字不能收。"""


def problem(text: str) -> str | None:
    """这段文字哪里不行；没问题返回 None。"""
    folded = unicodedata.normalize("NFKC", text).lower()
    squeezed = _SEPARATORS.sub("", folded)
    if any(word in squeezed for word in CONTACT_WORDS):
        return "不能包含联系方式（微信、电话、QQ、学号等）"
    if _DIGITS.search(squeezed):
        return "不能包含 5 位以上的数字（电话、学号、取件码都不要写在这里）"
    if _ROOM.search(squeezed):
        return "不能写到房间号，交接只到楼栋大厅"
    if any(unicodedata.category(ch) in ("Cc", "Cf") and ch not in "\n" for ch in text):
        return "不能包含看不见的控制字符"
    return None


def clean(text: str, *, limit: int) -> str:
    """检查一段要显示给别人的文字。返回去掉首尾空白后的原文；不合格抛 ``Unclean``。"""
    text = text.strip()
    if len(text) > limit:
        raise Unclean(f"太长了，最多 {limit} 个字")
    found = problem(text)
    if found:
        raise Unclean(found)
    return text
