"""Excel exports of the material list (物料清单) and the quote (报价单). Values, not formulas, so any reader
(including #27's checker) sees the same numbers Excel shows; layout follows a typical event-company sheet."""
from __future__ import annotations

import io
import time

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .money import fen_to_yuan

THIN = Side(style="thin", color="999999")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="DBEAFE")
BOLD = Font(bold=True)


def _header(ws, title, sub, cols, widths):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols))
    ws.cell(1, 1, title).font = Font(bold=True, size=15)
    ws.cell(1, 1).alignment = Alignment(horizontal="center")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(cols))
    ws.cell(2, 1, sub).alignment = Alignment(horizontal="center")
    for i, (c, w) in enumerate(zip(cols, widths), 1):
        cell = ws.cell(4, i, c)
        cell.font, cell.fill, cell.border = BOLD, HEAD, BOX
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w


def bom_xlsx(project: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "物料清单"
    b, v = project["brief"], project["venue"]
    cols = ["序号", "物料编号", "名称", "规格（宽×高/长×宽）", "材质", "数量", "单位", "单件面积(㎡)", "合计面积(㎡)", "点位", "区域"]
    _header(ws, f"物料清单 · {b.get('title', '')}", f"场地：{v['name']}　日期：{b.get('date', '')}　生成：{time.strftime('%Y-%m-%d %H:%M')}",
            cols, [6, 11, 16, 20, 36, 7, 7, 12, 12, 30, 9])
    r = 5
    from decimal import Decimal
    for i, g in enumerate(project["bom"], 1):
        area = g.get("area_each")
        tot = str((Decimal(area) * g["qty"]).quantize(Decimal("0.01"))) if area else ""
        row = [i, g["item_no"], g["name"], g["spec"], g["material"], g["qty"], g["unit"], float(area) if area else "", float(tot) if tot else "",
               "、".join(g.get("points", [])), g.get("zone", "")]
        for c, val in enumerate(row, 1):
            cell = ws.cell(r, c, val)
            cell.border = BOX
            cell.alignment = Alignment(vertical="center", wrap_text=c in (5, 10))
        r += 1
    ws.cell(r + 1, 1, "说明：尺寸单位 mm；印刷物料的出血、分辨率和文件命名见 #29 印刷文件。").font = Font(color="666666")
    ws.freeze_panes = "A5"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def quote_xlsx(project: dict) -> bytes:
    """报价单: 序号 编号 名称 规格 材质 单位 数量 面积 单价 金额 备注, then 小计/管理费/税额/价税合计/大写."""
    q = project["quote"]
    wb = Workbook()
    ws = wb.active
    ws.title = "报价单"
    b, v = project["brief"], project["venue"]
    cols = ["序号", "编号", "项目名称", "规格", "材质/说明", "单位", "数量", "单件面积(㎡)", "单价(元)", "金额(元)", "备注"]
    _header(ws, f"报价单 · {b.get('title', '')}", f"客户场地：{v['name']}　活动日期：{b.get('date', '')}　报价日期：{time.strftime('%Y-%m-%d')}　币种：人民币",
            cols, [6, 10, 16, 22, 34, 7, 8, 12, 11, 13, 18])
    r = 5
    for i, l in enumerate(q["lines"], 1):
        row = [i, l["item_no"], l["name"], l["spec"], l["material"], l["unit"], l["qty"],
               float(l["area_each"]) if l.get("area_each") else "", float(fen_to_yuan(l["price_fen"])), float(fen_to_yuan(l["amount_fen"])),
               ("点位 " + "、".join(l["points"][:6]) + ("…" if len(l["points"]) > 6 else "")) if l.get("points") else ""]
        for c, val in enumerate(row, 1):
            cell = ws.cell(r, c, val)
            cell.border = BOX
            if c in (9, 10):
                cell.number_format = "#,##0.00"
            cell.alignment = Alignment(vertical="center", wrap_text=c in (5, 11))
        r += 1
    foot = [("小计", q["subtotal_fen"], ""), (f"管理费（{float(q['mgmt_rate']) * 100:g}%）", q["mgmt_fen"], "小计 × 管理费率"),
            ("不含税合计", q["pretax_fen"], "小计 + 管理费"), (f"税额（{float(q['tax_rate']) * 100:g}%）", q["tax_fen"], "不含税合计 × 税率"),
            ("价税合计", q["total_fen"], "不含税合计 + 税额")]
    for label, fen, note in foot:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
        ws.cell(r, 1, label).alignment = Alignment(horizontal="right")
        ws.cell(r, 1).font = BOLD
        c = ws.cell(r, 10, float(fen_to_yuan(fen)))
        c.number_format, c.font, c.border = "#,##0.00", BOLD, BOX
        ws.cell(r, 11, note).font = Font(color="666666")
        r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    ws.cell(r, 1, "大写金额").font = BOLD
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=11)
    ws.cell(r, 3, "人民币" + q["total_daxie"]).font = Font(bold=True, size=12)
    r += 2
    for t in ("报价有效期 15 天；按实际搭建面积结算，增减项按本价格表单价计。", "价格表为自拟示例，可在工作台“价格表”中修改。"):
        ws.cell(r, 1, t).font = Font(color="666666")
        r += 1
    ws.freeze_panes = "A5"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
