"""Money in integer fen (分), RMB uppercase (大写) both ways. No float ever touches a total.

Rules used everywhere in the workbench (and written in the README):
- 单价存到分；面积按 米 计算、四舍五入到 0.01 ㎡；金额 = 数量 × 面积 × 单价，四舍五入到分（ROUND_HALF_UP）。
- 税额 = 不含税合计 × 税率，四舍五入到分；价税合计 = 不含税合计 + 税额。
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

DIGITS = "零壹贰叁肆伍陆柒捌玖"
DIGIT_VAL = {c: i for i, c in enumerate(DIGITS)}
DIGIT_VAL.update({"〇": 0, "两": 2})
# common wrong-but-seen forms, accepted when parsing so a sloppy sheet is still checkable
LOOSE = dict(zip("一二三四五六七八九", range(1, 10)))
UNITS = ["", "拾", "佰", "仟"]
BIG = ["", "万", "亿", "万亿"]


def D(x) -> Decimal:
    if isinstance(x, Decimal):
        return x
    if x is None or x == "":
        raise InvalidOperation("empty")
    if isinstance(x, float):
        x = repr(x)
    s = str(x).strip().replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").replace("元", "")
    return Decimal(s)


def to_fen(yuan) -> int:
    return int((D(yuan) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def fen_to_yuan(fen: int) -> Decimal:
    return (Decimal(int(fen)) / 100).quantize(Decimal("0.01"))


def fmt(fen: int) -> str:
    """12345678 -> '123,456.78'"""
    neg = fen < 0
    y, f = divmod(abs(int(fen)), 100)
    s = f"{y:,}.{f:02d}"
    return ("-" if neg else "") + s


def round_area(w_mm, h_mm) -> Decimal:
    """Area in ㎡, 2 decimals, from millimetres."""
    return (D(w_mm) * D(h_mm) / Decimal(1_000_000)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def line_amount(qty, unit_price_fen: int, area=None) -> int:
    q = D(qty) * (D(area) if area is not None else 1)
    return int((q * unit_price_fen).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def pct(base_fen: int, rate) -> int:
    return int((Decimal(base_fen) * D(rate)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _section(n: int) -> str:
    """0..9999 -> uppercase with inner zeros collapsed (no leading zero)."""
    out, zero = "", False
    for i in range(3, -1, -1):
        d = n // 10**i % 10
        if d == 0:
            if out:
                zero = True
            continue
        if zero:
            out += "零"
            zero = False
        out += DIGITS[d] + UNITS[i]
    return out


def daxie(fen: int) -> str:
    """Standard Chinese financial uppercase: 12345.60 -> 人民币壹万贰仟叁佰肆拾伍元陆角整 style.

    Follows the 《支付结算办法》 writing rules: '元' then '整' when no 分; 角 without 分 ends with 整;
    zeros inside the integer part collapse to one 零; 元 followed by 0 角 and non-zero 分 writes 零.
    """
    if fen < 0:
        return "负" + daxie(-fen)
    yuan, rem = divmod(int(fen), 100)
    jiao, fen_ = divmod(rem, 10)
    if yuan == 0 and rem == 0:
        return "零元整"
    # re-assemble from high to low; insert 零 where a lower section starts below 1000
    int_part = ""
    secs = []
    n, i = yuan, 0
    while n:
        secs.append((n % 10000, i))
        n //= 10000
        i += 1
    secs.reverse()
    for k, (sec, idx) in enumerate(secs):
        if sec == 0:
            continue
        if int_part and (sec < 1000 or any(s == 0 for s, _ in secs[k - 1:k])):
            if not int_part.endswith("零"):
                int_part += "零"
        int_part += _section(sec) + BIG[idx]
    out = int_part + "元" if yuan else ""
    if jiao:
        out += DIGITS[jiao] + "角"
    elif fen_ and yuan:
        out += "零"
    if fen_:
        out += DIGITS[fen_] + "分"
    else:
        out += "整"
    return out


_STRIP = re.compile(r"^(人民币|RMB|rmb|大写|金额|[：:（）()\s])+")


def parse_daxie(s: str) -> int | None:
    """Uppercase back to fen. Returns None when it cannot be read as money at all."""
    if s is None:
        return None
    s = str(s).strip()
    s = _STRIP.sub("", s).replace(" ", "").replace("圆", "元").replace("正", "整")
    if not s:
        return None
    neg = s.startswith("负")
    if neg:
        s = s[1:]
    vals = {**DIGIT_VAL, **LOOSE}
    small = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}
    total = Decimal(0)
    section = 0
    digit = 0
    seen = False
    for ch in s:
        if ch in vals:
            digit = vals[ch]
            seen = True
        elif ch in small:
            section += (digit or 1) * small[ch]
            digit = 0
            seen = True
        elif ch in ("万", "亿"):
            mult = 10000 if ch == "万" else 100000000
            total = (total + section + digit) * mult if ch == "亿" else total + (section + digit) * mult
            section = digit = 0
            seen = True
        elif ch == "元":
            total += section + digit
            section = digit = 0
            seen = True
        elif ch == "角":
            total += Decimal(digit) / 10
            digit = 0
        elif ch == "分":
            total += Decimal(digit) / 100
            digit = 0
        elif ch == "整":
            pass
        else:
            return None
    total += section + digit
    if not seen:
        return None
    fen = int((total * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return -fen if neg else fen


def daxie_style_issues(s: str) -> list[str]:
    """Writing-rule problems in an uppercase amount that still parses (e.g. 小写数字, 缺'整')."""
    issues = []
    t = _STRIP.sub("", str(s or "")).replace(" ", "")
    if any(c in t for c in "一二三四五六七八九十百千"):
        issues.append("用了小写汉字（一二三/十百千），应写壹贰叁/拾佰仟")
    if t and not t.endswith(("整", "正", "分")):
        issues.append("到元或角为止时应以“整”字结尾")
    return issues
