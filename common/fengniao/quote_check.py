"""#27 报价单核算：读任意版式的报价单（xlsx / csv），逐格复算，找出错漏并给出修正值。

- 读表：在前 30 行里按同义词找表头（支持两行表头、合并单元格），表头下方是明细，
  遇到“小计 / 管理费 / 不含税 / 税额 / 价税合计 / 大写”等字样的行即为合计区（标签可以在任意一列）。
- 复算：全部用整数“分”计算，四舍五入 ROUND_HALF_UP（口径见 money.py）。
- 对照：价格表（与 #26 共用）、点位清单 / 物料清单（来自工作台项目，或上传的表）。
- 输出：问题清单（类型、严重程度、单元格、当前值、应为）、批注版 Excel（原表 + 红底 + 批注 + 核对结果页）、
  修正版 Excel（按工作台格式重排，合计和大写全部重算）。
"""
from __future__ import annotations

import copy
import csv
import io
import random
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import catalog
from .money import daxie, daxie_style_issues, fen_to_yuan, line_amount, parse_daxie, pct, round_area, to_fen

# ------------------------------------------------------------------ issue types
TYPES = {
    "AMOUNT": ("金额≠数量×单价", "error"),
    "AREA": ("面积与规格不符", "error"),
    "PRICE": ("单价与价格表不符", "error"),
    "UNIT": ("单位与价格表不一致", "error"),
    "SUBTOTAL": ("小计≠明细金额之和", "error"),
    "MGMT": ("管理费算错", "error"),
    "PRETAX": ("不含税合计算错", "error"),
    "TAX": ("税额算错", "error"),
    "TAX_RATE": ("税率口径混用", "error"),
    "TOTAL": ("价税合计算错", "error"),
    "DAXIE": ("大写与小写金额不符", "error"),
    "DAXIE_STYLE": ("大写书写不规范", "warn"),
    "MISSING": ("漏项（点位清单有、报价单没有）", "error"),
    "EXTRA": ("多项（报价单有、点位清单没有）", "error"),
    "QTY_POINTS": ("数量与点位清单不符", "error"),
    "DUPLICATE": ("重复行", "error"),
    "EMPTY": ("缺数量或单价", "error"),
    "NOT_NUMBER": ("不是数字", "error"),
    "NEGATIVE": ("出现负数或零", "error"),
    "DECIMALS": ("金额超过两位小数", "error"),
    "SPEC": ("规格读不出尺寸", "warn"),
    "UNKNOWN_ITEM": ("价格表里没有这个项目", "warn"),
    "NO_FOOTER": ("缺少合计/税额/大写行", "warn"),
    "FORMULA": ("公式没有缓存结果", "warn"),
    "CASCADE": ("合计需随明细一起更正", "info"),
}
SERVICE_KINDS = {"design", "labor", "transport"}
AREA_UNITS = {"㎡", "m2", "m²", "平方米", "平米", "平方", "平方m", "m^2"}

HEADER_RULES = [  # (role, patterns) — checked in order, first hit wins for a column
    ("seq", ["序号", "序"]),
    ("area_total", ["合计面积", "总面积"]),
    ("area", ["单件面积", "面积", "平方"]),
    ("price", ["单价", "价格(元)", "单价(元)"]),
    ("amount", ["金额", "合价", "总价", "小计", "合计"]),
    ("qty", ["数量", "数目", "件数"]),
    ("unit", ["单位"]),
    ("spec", ["规格", "尺寸", "尺码"]),
    ("material", ["材质", "材料", "说明", "工艺"]),
    ("code", ["物料编号", "编号", "编码", "代码", "货号", "点位"]),
    ("name", ["名称", "项目", "品名", "物料", "内容"]),
    ("note", ["备注"]),
]
FOOTER_RULES = [  # order matters
    ("daxie", r"大写"),
    ("pretax", r"不含税"),
    ("total", r"价税合计|(?<!不)含税合计|(?<!不)含税总价|总计|应付总额|合计金额\(含税\)|报价总额"),
    ("tax", r"税额|税金|增值税|税费|税\s*[（(]|^税$|税点"),
    ("mgmt", r"管理费|服务费|综合费"),
    ("subtotal", r"小计|^合计|合\s*计"),
]
FOOTER_NAMES = {"subtotal": "小计", "mgmt": "管理费", "pretax": "不含税合计", "tax": "税额", "total": "价税合计", "daxie": "大写金额"}


# ------------------------------------------------------------------ helpers
def ref(row: int, col: int) -> str:
    return f"{get_column_letter(col)}{row}"


def norm(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).replace("（", "(").replace("）", ")")


_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def num(v):
    """(Decimal | None, problem) — problem is '' / 'empty' / 'text'."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, "empty"
    if isinstance(v, bool):
        return None, "text"
    if isinstance(v, (int, float, Decimal)):
        return Decimal(repr(v)) if isinstance(v, float) else Decimal(v), ""
    s = str(v).replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").strip()
    m = _NUM.search(s)
    if not m:
        return None, "text"
    return Decimal(m.group(0)), ""


def dec2(d: Decimal) -> bool:
    """True when d has at most 2 decimals (tolerating float noise)."""
    q = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return abs(q - d) < Decimal("0.000001")


UNIT_MM = {"mm": 1, "毫米": 1, "cm": 10, "厘米": 10, "m": 1000, "米": 1000}
_SPEC = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|米)?\s*[×xX*＊✕乘]\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|米)?", re.I)


def parse_spec(s):
    """'3000×2000mm' / '3m×2m' / '300x200cm' / '3000*2000' -> (w_mm, h_mm) or None."""
    if not s:
        return None
    m = _SPEC.search(str(s))
    if not m:
        return None
    a, ua, b, ub = Decimal(m.group(1)), (m.group(2) or "").lower(), Decimal(m.group(3)), (m.group(4) or "").lower()
    unit = ub or ua
    if not unit:
        tail = str(s)[m.end():m.end() + 4].lower()
        unit = next((u for u in ("mm", "cm", "毫米", "厘米", "米", "m") if tail.startswith(u)), "")
    if not unit:
        unit = "m" if a <= 30 and b <= 30 else "mm"
    fa = UNIT_MM.get(ua or unit, 1)
    fb = UNIT_MM.get(unit, 1)
    return a * fa, b * fb


def is_area_unit(u) -> bool:
    return norm(u).lower() in AREA_UNITS


# ------------------------------------------------------------------ data model
@dataclass
class Line:
    row: int
    cells: dict  # role -> (col, raw value)
    code: str = ""
    name: str = ""
    spec: str = ""
    unit: str = ""
    material: str = ""
    qty: Decimal | None = None
    price_fen: int | None = None
    area: Decimal | None = None
    amount_fen: int | None = None
    kind: str | None = None
    fix: dict = field(default_factory=dict)  # role -> corrected value
    drop: bool = False

    def col(self, role):
        return self.cells.get(role, (None, None))[0]

    def raw(self, role):
        return self.cells.get(role, (None, None))[1]


@dataclass
class Sheet:
    grid: list  # list of rows (list of raw values), 0-based
    header_row: int  # 1-based
    cols: dict  # role -> col (1-based)
    lines: list
    footers: dict  # role -> {row, col, raw, fen | text, label, rate}
    sheet_name: str = ""
    title: str = ""
    formulas: list = field(default_factory=list)


def read_grid(data: bytes, filename: str = "") -> tuple[list, list[tuple[str, list]], list]:
    """Return candidate sheets [(name, grid)] and formula cells without cached values."""
    fn = (filename or "").lower()
    if fn.endswith(".csv") or not data[:2] == b"PK":
        text = None
        for enc in ("utf-8-sig", "gb18030", "utf-16"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("读不出文件编码：请另存为 UTF-8 或 Excel 格式")
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",\t;") if text.strip() else csv.excel
        rows = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
        return [("CSV", rows)], []
    wb_v = load_workbook(io.BytesIO(data), data_only=True)
    wb_f = load_workbook(io.BytesIO(data), data_only=False)
    out, formulas = [], []
    for ws in wb_v.worksheets:
        if ws.title == "核对结果":
            continue
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wf = wb_f[ws.title]
        for row in wf.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    v = ws.cell(c.row, c.column).value
                    if v is None:
                        formulas.append((ws.title, c.row, c.column))
        out.append((ws.title, rows))
    return out, formulas


def _role_of(text: str):
    t = norm(text)
    if not t or len(t) > 16:
        return None
    for role, pats in HEADER_RULES:
        if any(p in t for p in pats):
            return role
    return None


def _footer_role(row_vals) -> tuple[str | None, str]:
    texts = [norm(v) for v in row_vals if isinstance(v, str) and v.strip()]
    for t in texts:
        if len(t) > 30:
            continue
        for role, pat in FOOTER_RULES:
            if re.search(pat, t):
                if role == "subtotal" and ("面积" in t):
                    continue
                return role, t
    return None, ""


def find_header(grid, min_roles=3):
    best = (0, None, {})
    for i, row in enumerate(grid[:30]):
        cols = {}
        for j, v in enumerate(row):
            if isinstance(v, str):
                r = _role_of(v)
                if r and r not in cols:
                    cols[r] = j + 1
        if len(cols) < 2:
            continue
        # two-row header: merge roles found in the next row (e.g. 金额 over 单价/合价)
        nxt = grid[i + 1] if i + 1 < len(grid) else []
        numeric = any(isinstance(v, (int, float)) and not isinstance(v, bool) or
                      (isinstance(v, str) and re.fullmatch(r"[¥￥]?\s*-?[\d,]+(\.\d+)?\s*", v)) for v in nxt)
        if nxt and not numeric:
            for j, v in enumerate(nxt):
                if isinstance(v, str) and len(norm(v)) <= 6:
                    r = _role_of(v)
                    if not r:
                        continue
                    if j + 1 in cols.values() or r not in cols:
                        # a sub-header (e.g. 单价 / 合价 under a merged 金额) overrides the group label
                        for k in [k for k, c in cols.items() if c == j + 1]:
                            del cols[k]
                        cols[r] = j + 1
        score = len(cols) + (2 if "qty" in cols else 0) + (2 if "price" in cols else 0) + (2 if "amount" in cols else 0)
        if score > best[0] and len(cols) >= min_roles:
            best = (score, i, cols)
    return best[1], best[2]


def parse(data: bytes, filename: str = "") -> Sheet:
    sheets, formulas = read_grid(data, filename)
    chosen = None
    for name, grid in sheets:
        hi, cols = find_header(grid)
        if hi is not None and ("amount" in cols or "price" in cols):
            chosen = (name, grid, hi, cols)
            break
    if not chosen:
        raise ValueError("没找到表头：表里要有“名称、数量、单价、金额”等列名")
    name, grid, hi, cols = chosen
    # second header row is skipped if it only carries header words
    start = hi + 1
    if start < len(grid) and sum(1 for v in grid[start] if isinstance(v, str) and _role_of(v)) >= 2:
        start += 1
    title = next((str(v) for r in grid[:hi] for v in r if isinstance(v, str) and v.strip()), "")
    lines, footers = [], {}
    for i in range(start, len(grid)):
        row = grid[i] + [None] * 30
        r1 = i + 1
        role, label = _footer_role(row[:40])
        if role:
            if role in footers:
                continue
            f = {"row": r1, "label": label}
            m = re.search(r"(\d+(?:\.\d+)?)\s*%", label)
            if m:
                f["rate"] = Decimal(m.group(1)) / 100
            if role == "daxie":
                for j, v in enumerate(row[:40]):
                    if isinstance(v, str) and v.strip() and "大写" not in v and parse_daxie(v) is not None:
                        f.update(col=j + 1, raw=v, text=v)
                        break
                else:
                    # label and amount in the same cell, e.g. "大写：人民币壹万元整"
                    for j, v in enumerate(row[:40]):
                        if isinstance(v, str) and "大写" in v:
                            t = re.sub(r"^.*?大写[^：:]*[：:]?", "", v)
                            if t and parse_daxie(t) is not None:
                                f.update(col=j + 1, raw=v, text=t)
                                break
            else:
                cand = []
                if cols.get("amount"):
                    cand.append(cols["amount"])
                cand += [j + 1 for j in range(len(row[:40]) - 1, -1, -1)]
                for c in cand:
                    v = row[c - 1]
                    d, prob = num(v)
                    if d is not None and not (isinstance(v, str) and "%" in v):
                        f.update(col=c, raw=v, dec=d, fen=to_fen(d))
                        break
                # a rate written in its own cell, e.g. "税率 6%"
                if "rate" not in f:
                    for v in row[:40]:
                        if isinstance(v, str):
                            m = re.search(r"(\d+(?:\.\d+)?)\s*%", v)
                            if m:
                                f["rate"] = Decimal(m.group(1)) / 100
            footers[role] = f
            continue
        if footers:
            continue  # anything after the totals block is notes
        vals = {r: (c, row[c - 1]) for r, c in cols.items()}
        nonempty = [v for _, v in vals.values() if v not in (None, "") and not (isinstance(v, str) and not v.strip())]
        if not nonempty:
            continue
        nm = vals.get("name", (None, None))[1]
        if (nm is None or not str(nm).strip()) and all(vals.get(k, (0, None))[1] in (None, "") for k in ("qty", "price", "amount")):
            continue
        ln = Line(row=r1, cells=vals)
        ln.code = str(vals.get("code", (0, ""))[1] or "").strip()
        ln.name = str(nm or "").strip()
        ln.spec = str(vals.get("spec", (0, ""))[1] or "").strip()
        ln.unit = str(vals.get("unit", (0, ""))[1] or "").strip()
        ln.material = str(vals.get("material", (0, ""))[1] or "").strip()
        lines.append(ln)
    return Sheet(grid=grid, header_row=hi + 1, cols=cols, lines=lines, footers=footers, sheet_name=name, title=title, formulas=formulas)


# ------------------------------------------------------------------ points list
def resolve_kind(code: str, name: str, prices: dict) -> str | None:
    by_code = {it["code"].upper(): it for it in prices["items"]}
    if code:
        pre = re.split(r"[-_ ]", code.strip().upper())[0]
        if pre in by_code:
            return by_code[pre]["kind"]
    n = norm(name)
    if not n:
        return None
    best, bl = None, 0
    for it in prices["items"]:
        nm = norm(it["name"])
        if nm and (nm in n or n in nm) and len(nm) > bl:
            best, bl = it["kind"], len(nm)
    syn = {"宴会椅": "seats", "座椅": "seats", "椅": "seats", "座位牌": "tablecard", "桌牌": "tablecard", "胸牌": "badge",
           "工作证": "badge", "展架": "xbanner", "背景墙": "backdrop", "拍照墙": "signwall", "签名墙": "signwall", "指示牌": "guide",
           "导视": "guide", "圆桌": "round", "音箱": "speaker", "灯光": "light", "地毯": "carpet"}
    if not best:
        for k, v in syn.items():
            if k in n:
                return v
    return best


def points_from_project(project: dict) -> list[dict]:
    return [{"code": g["item_no"], "name": g["name"], "kind": g["kind"], "qty": Decimal(g["qty"]), "spec": g.get("spec", ""),
             "size": g.get("size"), "points": g.get("points", [])} for g in project.get("bom", [])]


def points_from_file(data: bytes, filename: str, prices: dict) -> list[dict]:
    """An uploaded 点位清单 / 物料清单: one row per point (qty 1) or per material (with 数量)."""
    sheets, _ = read_grid(data, filename)
    for _, grid in sheets:
        hi, cols = find_header(grid, min_roles=2)
        if hi is None or "name" not in cols:
            continue
        out = []
        for row in grid[hi + 1:]:
            row = list(row) + [None] * 30
            nm = row[cols["name"] - 1]
            if not nm or not str(nm).strip():
                continue
            code = str(row[cols["code"] - 1] or "").strip() if "code" in cols else ""
            q = num(row[cols["qty"] - 1])[0] if "qty" in cols else Decimal(1)
            spec = str(row[cols["spec"] - 1] or "") if "spec" in cols else ""
            kind = resolve_kind(code, str(nm), prices)
            out.append({"code": code, "name": str(nm).strip(), "kind": kind, "qty": q if q is not None else Decimal(1), "spec": spec})
        # per-point lists (codes like A01) are summed by kind
        price_codes = {it["code"].upper() for it in prices["items"]}
        if out and not any(re.split(r"[-_ ]", (p["code"] or "").upper())[0] in price_codes for p in out):
            agg = {}
            for p in out:
                k = p["kind"] or p["name"]
                a = agg.setdefault(k, {"code": "", "name": p["name"].split("（")[0], "kind": p["kind"], "qty": Decimal(0), "spec": p["spec"]})
                a["qty"] += p["qty"]
            out = list(agg.values())
        return out
    raise ValueError("点位清单里没找到“名称”列")


# ------------------------------------------------------------------ checking
@dataclass
class Issue:
    type: str
    msg: str
    row: int | None = None
    col: int | None = None
    current: str = ""
    fix: str = ""
    code: str = ""  # line code (or footer role) the issue is about
    severity: str = ""

    def as_dict(self):
        name, sev = TYPES[self.type]
        return {"type": self.type, "type_name": name, "severity": self.severity or sev, "msg": self.msg,
                "cell": ref(self.row, self.col) if self.row and self.col else "", "row": self.row, "col": self.col,
                "current": self.current, "fix": self.fix, "code": self.code}


def yuan(fen) -> str:
    return f"{fen_to_yuan(fen):,.2f}" if fen is not None else ""


def check(sheet: Sheet, points: list[dict] | None = None, prices: dict | None = None) -> dict:
    prices = prices or catalog.load_prices()
    pk = catalog.by_kind(prices)
    issues: list[Issue] = []
    add = issues.append
    if sheet.formulas:
        add(Issue("FORMULA", f"有 {len(sheet.formulas)} 个公式单元格没有保存计算结果（文件没在 Excel 里打开保存过），这些格按空值处理。"
                  "请在 Excel / WPS 中打开后保存再上传。"))
    seen = {}
    for ln in sheet.lines:
        code = ln.code or ln.name
        ln.kind = resolve_kind(ln.code, ln.name, prices)
        it = pk.get(ln.kind) if ln.kind else None
        # --- numbers present and valid
        for role, label in (("qty", "数量"), ("price", "单价"), ("amount", "金额")):
            c = ln.col(role)
            if not c:
                continue
            d, prob = num(ln.raw(role))
            if prob == "empty":
                add(Issue("EMPTY", f"第 {ln.row} 行「{ln.name}」{label}是空的", ln.row, c, "", "", code))
            elif prob == "text":
                add(Issue("NOT_NUMBER", f"第 {ln.row} 行「{ln.name}」{label}“{ln.raw(role)}”不是数字", ln.row, c, str(ln.raw(role)), "", code))
            elif d is not None and d <= 0:
                add(Issue("NEGATIVE", f"第 {ln.row} 行「{ln.name}」{label}为 {d}", ln.row, c, str(d), "", code))
            if d is not None:
                if role == "qty":
                    ln.qty = d
                elif role == "price":
                    if not dec2(d):
                        add(Issue("DECIMALS", f"第 {ln.row} 行单价 {d} 超过两位小数（到分为止）", ln.row, c, str(d),
                                  str(d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)), code))
                    ln.price_fen = to_fen(d)
                else:
                    if not dec2(d):
                        add(Issue("DECIMALS", f"第 {ln.row} 行金额 {d} 超过两位小数（到分为止）", ln.row, c, str(d),
                                  str(d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)), code))
                    ln.amount_fen = to_fen(d)
        if ln.col("area"):
            d, prob = num(ln.raw("area"))
            ln.area = d
        # --- duplicate
        key = (ln.code or "") + "|" + norm(ln.name) + "|" + norm(ln.spec)
        if key in seen and (ln.code or ln.name):
            add(Issue("DUPLICATE", f"第 {ln.row} 行与第 {seen[key]} 行重复（{ln.code} {ln.name} {ln.spec}），删除这一行",
                      ln.row, ln.col("name") or ln.col("code"), ln.name, "删除本行", code))
            ln.drop = True
            continue
        seen[key] = ln.row
        # --- price list
        if it:
            lp = to_fen(it["price"])
            if ln.price_fen is not None and ln.price_fen != lp:
                add(Issue("PRICE", f"第 {ln.row} 行「{ln.name}」单价 {yuan(ln.price_fen)}，价格表为 {yuan(lp)} 元/{it['unit']}",
                          ln.row, ln.col("price"), yuan(ln.price_fen), yuan(lp), code))
                ln.fix["price"] = lp
            if ln.unit and norm(ln.unit) != norm(it["unit"]) and not (is_area_unit(ln.unit) and is_area_unit(it["unit"])):
                add(Issue("UNIT", f"第 {ln.row} 行「{ln.name}」单位写的是“{ln.unit}”，价格表按“{it['unit']}”计价",
                          ln.row, ln.col("unit"), ln.unit, it["unit"], code))
                ln.fix["unit"] = it["unit"]
        elif ln.name and not ln.drop:
            add(Issue("UNKNOWN_ITEM", f"第 {ln.row} 行「{ln.name}」在价格表里找不到，单价无法核对", ln.row, ln.col("name"), ln.name, "", code))
        # --- area & amount
        unit = ln.fix.get("unit", ln.unit) or (it["unit"] if it else "")
        price = ln.fix.get("price", ln.price_fen)
        area = None
        if is_area_unit(unit):
            sz = parse_spec(ln.spec)
            if sz:
                area = round_area(*sz)
                if ln.area is not None and abs(ln.area - area) > Decimal("0.005"):
                    add(Issue("AREA", f"第 {ln.row} 行「{ln.name}」规格 {ln.spec} 算出面积 {area}㎡，表里写 {ln.area}㎡",
                              ln.row, ln.col("area"), str(ln.area), str(area), code))
                    ln.fix["area"] = area
            elif ln.area is not None:
                area = ln.area
                add(Issue("SPEC", f"第 {ln.row} 行「{ln.name}」规格“{ln.spec}”读不出宽×高，面积按表内 {ln.area}㎡ 计", ln.row,
                          ln.col("spec"), ln.spec, "", code))
            else:
                add(Issue("SPEC", f"第 {ln.row} 行「{ln.name}」按㎡计价但没有可读的规格或面积，金额无法核对", ln.row, ln.col("spec"), ln.spec, "", code))
        ln._area_used = area
        if ln.qty is not None and price is not None:
            exp = line_amount(ln.qty, price, area)
            ln.fix["amount_expected"] = exp
            if ln.amount_fen is not None and ln.amount_fen != exp:
                how = f"{ln.qty} × {area}㎡ × {yuan(price)}" if area is not None else f"{ln.qty} × {yuan(price)}"
                add(Issue("AMOUNT", f"第 {ln.row} 行「{ln.name}」金额 {yuan(ln.amount_fen)}，按 {how} 应为 {yuan(exp)}",
                          ln.row, ln.col("amount"), yuan(ln.amount_fen), yuan(exp), code))
                ln.fix["amount"] = exp

    # --- points list
    live = [ln for ln in sheet.lines if not ln.drop]
    if points is not None:
        matched = set()
        for pt in points:
            cand = [ln for ln in live if pt.get("code") and ln.code and ln.code.upper() == pt["code"].upper()]
            if not cand and pt.get("kind"):
                cand = [ln for ln in live if ln.kind == pt["kind"] and id(ln) not in matched]
                if len(cand) > 1 and pt.get("spec"):
                    sp = [ln for ln in cand if norm(ln.spec) == norm(pt["spec"])]
                    cand = sp or cand
            if not cand:
                cand = [ln for ln in live if norm(ln.name) == norm(pt["name"]) and id(ln) not in matched]
            if not cand:
                add(Issue("MISSING", f"漏项：点位清单里有「{pt['name']}」{pt.get('spec') or ''} × {pt['qty']}，报价单里没有",
                          None, None, "", f"补一行 {pt['name']} × {pt['qty']}", pt.get("code") or pt["name"]))
                continue
            ln = cand[0]
            matched.add(id(ln))
            if ln.qty is not None and ln.qty != pt["qty"]:
                add(Issue("QTY_POINTS", f"第 {ln.row} 行「{ln.name}」数量 {ln.qty}，点位清单为 {pt['qty']}",
                          ln.row, ln.col("qty"), str(ln.qty), str(pt["qty"]), ln.code or ln.name))
                ln.fix["qty"] = pt["qty"]
                # amount follows the corrected quantity
                price = ln.fix.get("price", ln.price_fen)
                if price is not None:
                    ln.fix["amount_expected"] = line_amount(pt["qty"], price, ln._area_used)
        for ln in live:
            if id(ln) in matched or ln.kind in SERVICE_KINDS:
                continue
            add(Issue("EXTRA", f"第 {ln.row} 行「{ln.name}」不在点位清单里，确认是否多报（修正版先删去；确需保留请补进点位清单）",
                      ln.row, ln.col("name"), ln.name, "删除本行或补到点位清单", ln.code or ln.name))
            ln.extra = True
        missing = [i for i in issues if i.type == "MISSING"]
    else:
        missing = []

    # --- footers: each checked against the numbers written right above it
    F = sheet.footers
    stated_sum = sum(ln.amount_fen or 0 for ln in sheet.lines)
    mgmt_rate = Decimal(str(prices.get("mgmt_rate", "0")))
    tax_rate = Decimal(str(prices.get("tax_rate", "0")))
    need = ["subtotal", "tax", "total", "daxie"]
    lack = [FOOTER_NAMES[k] for k in need if k not in F]
    if lack:
        add(Issue("NO_FOOTER", f"没找到：{'、'.join(lack)}，相应核对跳过"))
    # each footer is checked against the trusted value of the step before it, so one wrong cell is reported once
    corr_lines = corrected_lines(sheet, points, prices, missing)
    sub_corr = sum(l["amount_fen"] for l in corr_lines)
    # Each footer is accepted when it follows from ANY reasonable value of the step before (the stated one, the
    # sum of the stated lines, or the corrected lines), so one wrong cell is reported once, not down the chain.
    st = {k: F.get(k, {}).get("fen") for k in ("subtotal", "mgmt", "pretax", "tax", "total")}
    if st["subtotal"] is not None:
        f = F["subtotal"]
        if st["subtotal"] not in (stated_sum, sub_corr):
            add(Issue("SUBTOTAL", f"小计 {yuan(st['subtotal'])}，明细金额加起来是 {yuan(stated_sum)}", f["row"], f["col"], yuan(st["subtotal"]),
                      yuan(stated_sum), "subtotal"))
        elif st["subtotal"] != sub_corr:
            add(Issue("CASCADE", f"小计 {yuan(st['subtotal'])} 与表内明细一致，但明细更正后应为 {yuan(sub_corr)}", f["row"], f["col"],
                      yuan(st["subtotal"]), yuan(sub_corr), "subtotal"))
    subs = {x for x in (st["subtotal"], stated_sum, sub_corr) if x is not None}
    prim = st["subtotal"] if st["subtotal"] is not None else stated_sum

    def step(key, cands, prim_exp, label_fn):
        """cands: acceptable expected values; returns (accepted set, primary value)."""
        if st[key] is None:
            return cands, prim_exp
        if st[key] in cands:
            return {st[key]}, st[key]
        label_fn(prim_exp)
        return cands, prim_exp

    base = prim
    if "mgmt" in F:
        f = F["mgmt"]
        if "rate" in f and f["rate"] != mgmt_rate:
            add(Issue("TAX_RATE", f"管理费率写的是 {f['rate'] * 100:g}%，价格表约定 {mgmt_rate * 100:g}%", f["row"], f["col"],
                      f"{f['rate'] * 100:g}%", f"{mgmt_rate * 100:g}%", "mgmt"))
        mgs, mg_p = step("mgmt", {pct(c, mgmt_rate) for c in subs}, pct(prim, mgmt_rate), lambda e: add(Issue(
            "MGMT", f"管理费 {yuan(st['mgmt'])}，小计 {yuan(prim)} × {mgmt_rate * 100:g}% 应为 {yuan(e)}", f["row"], f["col"],
            yuan(st["mgmt"]), yuan(e), "mgmt")))
    else:
        mgs, mg_p = {0}, 0
    pres_c = {c + m for c in subs for m in mgs}
    if "pretax" in F:
        f = F["pretax"]
        pres, pre_p = step("pretax", pres_c, prim + mg_p, lambda e: add(Issue(
            "PRETAX", f"不含税合计 {yuan(st['pretax'])}，小计 + 管理费应为 {yuan(e)}", f["row"], f["col"], yuan(st["pretax"]), yuan(e), "pretax")))
    else:
        pres, pre_p = pres_c, prim + mg_p
    if "tax" in F:
        f = F["tax"]
        if "rate" in f and f["rate"] != tax_rate:
            add(Issue("TAX_RATE", f"税率写的是 {f['rate'] * 100:g}%，本单按 {tax_rate * 100:g}% 开票（价格表设置）", f["row"], f["col"],
                      f"{f['rate'] * 100:g}%", f"{tax_rate * 100:g}%", "tax"))

        def bad_tax(e):
            why = ""
            for other in (Decimal("0.13"), Decimal("0.09"), Decimal("0.03"), Decimal("0.01"), Decimal("0.06")):
                if other != tax_rate and any(st["tax"] == pct(p, other) for p in pres):
                    why = f"（这是按 {other * 100:g}% 算的，税率口径混用）"
                    break
            if not why and any(st["tax"] == pct(c, tax_rate) for c in subs) and pre_p != prim:
                why = "（税基用了小计，应为不含税合计）"
            add(Issue("TAX_RATE" if why else "TAX", f"税额 {yuan(st['tax'])}，{yuan(pre_p)} × {tax_rate * 100:g}% 应为 {yuan(e)}{why}",
                      f["row"], f["col"], yuan(st["tax"]), yuan(e), "tax"))
        taxes, tax_p = step("tax", {pct(p, tax_rate) for p in pres}, pct(pre_p, tax_rate), bad_tax)
    else:
        taxes, tax_p = {pct(p, tax_rate) for p in pres}, pct(pre_p, tax_rate)
    if "total" in F:
        f = F["total"]
        # a wrong tax rate carried into the total is the same mistake: accept stated tax too
        cands = {p + t for p in pres for t in taxes} | ({p + st["tax"] for p in pres} if st["tax"] is not None else set())
        step("total", cands, pre_p + tax_p, lambda e: add(Issue(
            "TOTAL", f"价税合计 {yuan(st['total'])}，不含税合计 + 税额应为 {yuan(e)}", f["row"], f["col"], yuan(st["total"]), yuan(e), "total")))
    total_stated = F.get("total", {}).get("fen")
    if "daxie" in F and F["daxie"].get("text"):
        f = F["daxie"]
        v = parse_daxie(f["text"])
        if total_stated is not None and v != total_stated:
            add(Issue("DAXIE", f"大写“{f['text']}”= {yuan(v) if v is not None else '读不出'} 元，与小写价税合计 {yuan(total_stated)} 不一致",
                      f["row"], f["col"], f["text"], "人民币" + daxie(total_stated), "daxie"))
        for s in daxie_style_issues(f["text"]):
            add(Issue("DAXIE_STYLE", f"大写金额：{s}", f["row"], f["col"], f["text"], "人民币" + daxie(v if v is not None else total_stated or 0), "daxie"))

    # --- the fully corrected chain
    corr = totals_from(corr_lines, mgmt_rate, tax_rate)
    if any(i.type in ("AMOUNT", "QTY_POINTS", "PRICE", "MISSING", "EXTRA", "DUPLICATE", "AREA") for i in issues):
        if F.get("total", {}).get("fen") is not None and F["total"]["fen"] != corr["total_fen"]:
            add(Issue("CASCADE", f"明细更正后，价税合计应为 {yuan(corr['total_fen'])}（人民币{corr['total_daxie']}）",
                      F["total"]["row"], F["total"]["col"], yuan(F["total"]["fen"]), yuan(corr["total_fen"]), "total"))
    out = [i.as_dict() for i in issues]
    sev_order = {"error": 0, "warn": 1, "info": 2}
    out.sort(key=lambda x: (sev_order[x["severity"]], x["row"] or 9999))
    return {"issues": out, "counts": {s: sum(1 for i in out if i["severity"] == s) for s in ("error", "warn", "info")},
            "stated": {k: F.get(k, {}).get("fen") for k in ("subtotal", "mgmt", "pretax", "tax", "total")} | {"daxie": F.get("daxie", {}).get("text"), "sum_lines": stated_sum},
            "corrected": corr, "corrected_lines": corr_lines, "rates": {"mgmt": str(mgmt_rate), "tax": str(tax_rate)}}


def corrected_lines(sheet: Sheet, points, prices, missing) -> list[dict]:
    pk = catalog.by_kind(prices)
    out = []
    for ln in sheet.lines:
        if ln.drop or getattr(ln, "extra", False):
            continue
        price = ln.fix.get("price", ln.price_fen)
        qty = ln.fix.get("qty", ln.qty)
        unit = ln.fix.get("unit", ln.unit)
        area = ln._area_used if hasattr(ln, "_area_used") else None
        amt = line_amount(qty, price, area) if qty is not None and price is not None else (ln.amount_fen or 0)
        out.append({"item_no": ln.code, "name": ln.name, "spec": ln.spec, "material": ln.material, "unit": unit,
                    "qty": qty if qty is not None else Decimal(0), "area_each": str(area) if area is not None else "",
                    "price_fen": price or 0, "amount_fen": amt, "points": [], "row": ln.row})
    for pt in points or []:
        key = pt.get("code") or pt["name"]
        if not any((i.code if isinstance(i, Issue) else i.get("code")) == key for i in missing):
            continue
        it = pk.get(pt.get("kind"))
        if not it:
            continue
        price = to_fen(it["price"])
        area = None
        if is_area_unit(it["unit"]):
            sz = pt.get("size") or parse_spec(pt.get("spec"))
            area = round_area(*sz) if sz else None
        out.append({"item_no": pt.get("code") or "", "name": pt["name"], "spec": pt.get("spec", ""), "material": it["material"],
                    "unit": it["unit"], "qty": pt["qty"], "area_each": str(area) if area is not None else "", "price_fen": price,
                    "amount_fen": line_amount(pt["qty"], price, area), "points": [], "added": True})
    return out


def totals_from(lines, mgmt_rate, tax_rate) -> dict:
    sub = sum(l["amount_fen"] for l in lines)
    mg = pct(sub, mgmt_rate)
    pre = sub + mg
    tax = pct(pre, tax_rate)
    return {"subtotal_fen": sub, "mgmt_fen": mg, "pretax_fen": pre, "tax_fen": tax, "total_fen": pre + tax, "total_daxie": daxie(pre + tax),
            "mgmt_rate": str(mgmt_rate), "tax_rate": str(tax_rate)}


def run(data: bytes, filename: str = "", points=None, prices=None) -> tuple[Sheet, dict]:
    sheet = parse(data, filename)
    return sheet, check(sheet, points, prices)


# ------------------------------------------------------------------ outputs
RED = PatternFill("solid", fgColor="FCA5A5")
YEL = PatternFill("solid", fgColor="FDE68A")


def annotated_xlsx(data: bytes, filename: str, result: dict) -> bytes:
    """Original workbook with wrong cells filled red and a comment saying what it should be, plus a 核对结果 sheet."""
    if data[:2] == b"PK" and not (filename or "").lower().endswith(".csv"):
        wb = load_workbook(io.BytesIO(data))
        ws = wb[result.get("sheet_name") or wb.sheetnames[0]] if result.get("sheet_name") in wb.sheetnames else wb.worksheets[0]
    else:
        sheets, _ = read_grid(data, filename)
        wb = Workbook()
        ws = wb.active
        ws.title = "原表"
        for row in sheets[0][1]:
            ws.append(list(row))
    for it in result["issues"]:
        if not it["row"] or not it["col"]:
            continue
        c = ws.cell(it["row"], it["col"])
        c.fill = RED if it["severity"] == "error" else YEL
        text = f"【{it['type_name']}】{it['msg']}" + (f"\n应为：{it['fix']}" if it["fix"] else "")
        if c.comment:
            text = c.comment.text + "\n\n" + text
        cm = Comment(text, "报价核算")
        cm.width, cm.height = 320, 140
        c.comment = cm
    rs = wb.create_sheet("核对结果", 0)
    rs.append(["序号", "严重程度", "类型", "单元格", "说明", "当前值", "应为"])
    for c in rs[1]:
        c.font = Font(bold=True)
    sev = {"error": "错误", "warn": "提醒", "info": "提示"}
    for i, it in enumerate(result["issues"], 1):
        rs.append([i, sev[it["severity"]], it["type_name"], it["cell"], it["msg"], it["current"], it["fix"]])
        if it["severity"] == "error":
            rs.cell(i + 1, 2).fill = RED
    c = result["corrected"]
    rs.append([])
    rs.append(["", "", "更正后", "", f"小计 {yuan(c['subtotal_fen'])}；管理费 {yuan(c['mgmt_fen'])}；不含税合计 {yuan(c['pretax_fen'])}；"
               f"税额 {yuan(c['tax_fen'])}；价税合计 {yuan(c['total_fen'])}（人民币{c['total_daxie']}）"])
    for col, w in zip("ABCDEFG", (6, 9, 22, 8, 80, 18, 28)):
        rs.column_dimensions[col].width = w
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _qty_out(q):
    q = Decimal(q)
    return int(q) if q == q.to_integral_value() else float(q)


def corrected_xlsx(sheet: Sheet, result: dict, meta: dict | None = None) -> bytes:
    """Corrected quote in the workbench's 报价单 layout, every total and the 大写 recomputed, plus a 修正记录 sheet."""
    from . import xlsx

    meta = meta or {}
    c = result["corrected"]
    lines = []
    for l in result["corrected_lines"]:
        lines.append({**l, "qty": _qty_out(l["qty"])})
    q = {"lines": lines, **c}
    title = re.sub(r"^报价单\s*[·:：]?\s*", "", sheet.title or "") or meta.get("title", "")
    project = {"brief": {"title": title, "date": meta.get("date", "")}, "venue": {"name": meta.get("venue", "—")}, "quote": q}
    wb = load_workbook(io.BytesIO(xlsx.quote_xlsx(project)))
    log = wb.create_sheet("修正记录")
    log.append(["原单元格", "类型", "原值", "改为", "说明"])
    for it in result["issues"]:
        if it["severity"] == "error":
            log.append([it["cell"], it["type_name"], it["current"], it["fix"], it["msg"]])
    for col, w in zip("ABCDE", (10, 20, 22, 30, 80)):
        log.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def grid_view(sheet: Sheet, result: dict, max_rows=300, max_cols=16) -> dict:
    """Sheet as display strings for the page, with per-cell issue markers."""
    marks = {}
    for i, it in enumerate(result["issues"]):
        if it["row"] and it["col"]:
            marks.setdefault(f"{it['row']},{it['col']}", []).append(i)
    rows = []
    for r, row in enumerate(sheet.grid[:max_rows], 1):
        cells = []
        for cidx, v in enumerate(list(row)[:max_cols], 1):
            if isinstance(v, float):
                s = f"{v:,.2f}" if not float(v).is_integer() or abs(v) >= 1000 else f"{v:g}"
            else:
                s = "" if v is None else str(v)
            cells.append(s)
        rows.append(cells)
    ncols = min(max_cols, max((len(r) for r in sheet.grid[:max_rows]), default=0))
    return {"rows": rows, "ncols": ncols, "marks": marks, "header_row": sheet.header_row,
            "cols": {k: get_column_letter(v) for k, v in sheet.cols.items()},
            "footer_rows": {k: v["row"] for k, v in sheet.footers.items()}, "lines": len(sheet.lines)}


# ------------------------------------------------------------------ mentor-style error injection (考题 / 评测)
MUTATIONS = ["qty", "price", "amount_typo", "area", "spec", "delete", "duplicate", "subtotal", "mgmt", "tax_rate",
             "total", "daxie", "extra", "unit", "price_amount"]
MUT_NAMES = {"qty": "改了某行数量（金额没跟着改）", "price": "改了某行单价", "amount_typo": "某行金额抄错一位", "area": "某行面积写错",
             "spec": "某行规格改了但面积没改", "delete": "删掉一行（漏项）", "duplicate": "复制了一行（重复）", "subtotal": "小计写错",
             "mgmt": "管理费算错", "tax_rate": "税额按 13%/3% 算（合计和大写也跟着改了）", "total": "价税合计写错", "daxie": "大写金额写错一个字",
             "extra": "多加一项点位清单里没有的", "unit": "某行单位写错", "price_amount": "某行单价和金额一起改（自洽但不符价格表）"}
# the issue types that count as "found" for each mutation
EXPECT = {"qty": {"AMOUNT", "QTY_POINTS"}, "price": {"PRICE", "AMOUNT"}, "amount_typo": {"AMOUNT", "DECIMALS"}, "area": {"AREA", "AMOUNT"},
          "spec": {"AREA", "AMOUNT", "SPEC"}, "delete": {"MISSING"}, "duplicate": {"DUPLICATE"}, "subtotal": {"SUBTOTAL"},
          "mgmt": {"MGMT"}, "tax_rate": {"TAX_RATE", "TAX"}, "total": {"TOTAL"}, "daxie": {"DAXIE", "DAXIE_STYLE"},
          "extra": {"EXTRA", "UNKNOWN_ITEM"}, "unit": {"UNIT"}, "price_amount": {"PRICE"}}
SWAP = {"壹": "贰", "贰": "叁", "叁": "肆", "肆": "伍", "伍": "陆", "陆": "柒", "柒": "捌", "捌": "玖", "玖": "壹", "万": "仟", "仟": "佰", "佰": "拾"}


def inject(q: dict, n: int = 5, seed: int | None = None, kinds: list[str] | None = None) -> tuple[dict, list[dict]]:
    """Return a copy of a workbench quote dict with n distinct mentor-style errors, and the answer key."""
    rnd = random.Random(seed)
    q = copy.deepcopy(q)
    lines = q["lines"]
    muts = kinds or rnd.sample(MUTATIONS, n)
    used_lines = set()
    point_lines = [i for i, l in enumerate(lines) if l.get("points") or not l["item_no"].split("-")[0] in ("SJ", "RG", "YS")]
    area_lines = [i for i, l in enumerate(lines) if l.get("area_each")]
    key = []

    def pick(pool):
        pool = [i for i in pool if i not in used_lines]
        if not pool:
            return None
        i = rnd.choice(pool)
        used_lines.add(i)
        return i

    # line edits first (indices refer to the original list), structural edits last
    order = sorted(muts, key=lambda m: ["qty", "price", "amount_typo", "area", "spec", "unit", "price_amount", "duplicate", "delete", "extra",
                                        "subtotal", "mgmt", "tax_rate", "total", "daxie"].index(m))
    deletes, dups, extras = [], [], []
    for m in order:
        if m in ("qty", "price", "amount_typo", "unit", "price_amount", "duplicate", "delete"):
            i = pick(point_lines)
        elif m in ("area", "spec"):
            i = pick(area_lines)
            if i is None:
                m = "qty"
                i = pick(point_lines)
        else:
            i = None
        if m in ("qty", "price", "amount_typo", "unit", "price_amount", "duplicate", "delete", "area", "spec") and i is None:
            continue
        l = lines[i] if i is not None else None
        tgt = l["item_no"] if l else m
        if m == "qty":
            orig = int(l["qty"])
            l["qty"] = max(1, orig + rnd.choice([-2, -1, 1, 2, 3]))
            if l["qty"] == orig:
                l["qty"] = orig + 1
        elif m == "price":
            l["price_fen"] = l["price_fen"] + rnd.choice([500, 1000, -500, 2000])
        elif m == "amount_typo":
            l["amount_fen"] = l["amount_fen"] + rnd.choice([100, 1000, 10000, -900, 9])
        elif m == "area":
            l["area_each"] = str(Decimal(l["area_each"]) + Decimal(rnd.choice(["0.5", "1.00", "-0.20", "2.4"])))
        elif m == "spec":
            w, h = parse_spec(l["spec"])
            l["spec"] = f"{int(w) + 1000}×{int(h)}mm"
        elif m == "unit":
            l["unit"] = {"㎡": "个", "个": "套", "把": "个", "张": "个", "组": "套"}.get(l["unit"], "套")
        elif m == "price_amount":
            l["price_fen"] = l["price_fen"] + 1000
            a = Decimal(l["area_each"]) if l.get("area_each") else None
            l["amount_fen"] = line_amount(l["qty"], l["price_fen"], a)
        elif m == "duplicate":
            dups.append(i)
        elif m == "delete":
            deletes.append(i)
        elif m == "extra":
            extras.append({"item_no": "LED-01", "name": "LED 拼接屏租赁", "spec": "P3.9 4000×2250mm", "material": "含视频处理器和技术员",
                           "unit": "㎡", "qty": 1, "area_each": "9.00", "price_fen": 35000, "amount_fen": 315000, "points": []})
            tgt = "LED-01"
        elif m == "subtotal":
            q["subtotal_fen"] += rnd.choice([10000, -10000, 900, 100000])
        elif m == "mgmt":
            q["mgmt_fen"] += rnd.choice([1000, -500, 12345])
        elif m == "tax_rate":
            r = Decimal(rnd.choice(["0.13", "0.03"]))
            q["tax_fen"] = pct(q["pretax_fen"], r)
            q["total_fen"] = q["pretax_fen"] + q["tax_fen"]
            q["total_daxie"] = daxie(q["total_fen"])
            q["tax_rate"] = str(r)
        elif m == "total":
            q["total_fen"] += rnd.choice([10000, -100, 90000])
        elif m == "daxie":
            s = q["total_daxie"]
            idx = [k for k, ch in enumerate(s) if ch in SWAP]
            rnd.shuffle(idx)
            for k in idx:
                t = s[:k] + SWAP[s[k]] + s[k + 1:]
                if parse_daxie(t) != q["total_fen"]:
                    break
            q["total_daxie"] = t
        key.append({"mutation": m, "name": MUT_NAMES[m], "target": tgt,
                    "line": l["name"] if l else ("LED 拼接屏租赁" if m == "extra" else "")})
    for i in sorted(dups, reverse=True):
        lines.insert(i + 1, copy.deepcopy(lines[i]))
    for i in sorted(deletes, reverse=True):
        # duplicates were inserted after their source; find the row by identity of item_no
        target = key[[k["mutation"] for k in key].index("delete")]["target"]
        for j, l in enumerate(lines):
            if l["item_no"] == target:
                del lines[j]
                break
    lines.extend(extras)
    return q, key


def quote_bytes(q: dict, title: str = "", venue: str = "", date: str = "") -> bytes:
    from . import xlsx

    return xlsx.quote_xlsx({"brief": {"title": title, "date": date}, "venue": {"name": venue}, "quote": q})


def found(key: list[dict], result: dict) -> list[bool]:
    """For each injected error, whether an issue of the right type points at the right line / footer."""
    out = []
    for k in key:
        exp = EXPECT[k["mutation"]]
        hit = False
        for it in result["issues"]:
            if it["type"] not in exp:
                continue
            if k["mutation"] in ("subtotal", "mgmt", "total", "daxie", "tax_rate"):
                hit = it["code"] == {"subtotal": "subtotal", "mgmt": "mgmt", "total": "total", "daxie": "daxie", "tax_rate": "tax"}[k["mutation"]]
            else:
                hit = it["code"] == k["target"] or (it["type"] == "MISSING" and it["code"] == k["target"])
            if hit:
                break
        out.append(hit)
    return out
