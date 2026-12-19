"""Write the #27 sample files (python orders/27-quote-check/backend/make_samples.py):

- 外部版式报价单_含错.xlsx：别家常见版式（标题两行、两行表头“金额”下分“单价/合价”、规格写 3m×2m / 80*200cm、
  金额带 ¥ 和千分位、数量写“4张”、合计标签在 B 列），里面故意留了 6 处错，答案在 外部版式报价单_答案.json。
- 外部版式报价单.csv：同一份表的 GBK 编码 CSV（无错，用来验证编码与版式识别）。
- 点位清单_示例.csv：按点位逐行列出（编号 A01…），用来演示“上传点位清单对照漏项”。
- 考题_随机改错5处.xlsx + 考题_答案.json：从示例项目报价单随机改错 5 处（固定随机种子，可复现）。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font  # noqa: E402

from fengniao import quote_check as qc, store  # noqa: E402

OUT = HERE / "samples"
OUT.mkdir(exist_ok=True)

ROWS = [  # 名称, 规格, 材质, 单位, 数量, 单价, 合价, 备注
    ("主背景板", "12m×3.8m", "桁架+喷绘布", "平方米", "1", "¥85.00", "¥3,876.00", ""),
    ("舞台", "15000*4600", "钢架+地毯", "㎡", "1", "¥120.00", "¥8,280.00", ""),
    ("签到拍照墙", "3m×2.4m", "桁架+喷绘布", "㎡", "1", "¥85.00", "¥612.00", ""),
    ("易拉宝", "80*200cm", "写真+铝架", "个", "4张", "¥120.00", "¥480.00", ""),
    ("门型展架", "80×180cm", "写真+铁架", "个", "1", "¥150.00", "¥150.00", ""),
    ("指引牌", "60×160cm", "KT板", "个", "2", "¥180.00", "¥360.00", ""),
    ("地贴", "1.2m×1.2m", "PVC", "㎡", "1", "¥90.00", "¥129.60", ""),
    ("吊旗", "60×90cm", "双面写真", "个", "6", "¥35.00", "¥210.00", ""),
    ("嘉宾证", "9×13cm", "铜版纸", "个", "165", "¥6.00", "¥990.00", ""),
    ("桌卡", "20×10cm", "铜版纸+亚克力座", "个", "44", "¥8.00", "¥352.00", ""),
    ("签到台", "", "长条桌+台布", "张", "2", "¥150.00", "¥300.00", ""),
    ("会议椅", "", "租赁", "把", "150", "¥15.00", "¥2,250.00", ""),
    ("讲台", "", "木质", "个", "1", "¥300.00", "¥300.00", ""),
    ("音响", "", "全频音箱", "组", "2", "¥900.00", "¥1,800.00", ""),
    ("灯光架", "", "LED 帕灯", "组", "2", "¥1,200.00", "¥2,400.00", ""),
    ("路引", "", "铁艺花柱", "个", "6", "¥80.00", "¥480.00", ""),
    ("红毯", "1.5m×12.6m", "展览地毯", "㎡", "1", "¥25.00", "¥472.50", ""),
    ("茶歇台", "", "长桌+台布", "张", "2", "¥200.00", "¥400.00", ""),
    ("设计费", "", "主视觉+延展", "项", "1", "¥3,000.00", "¥3,000.00", ""),
    ("搭建撤场人工", "", "", "工日", "5", "¥400.00", "¥2,000.00", ""),
    ("运输", "", "", "车次", "1", "¥600.00", "¥600.00", ""),
]


def clean_rows():
    return [list(r) for r in ROWS]


def totals(rows):
    from decimal import Decimal

    from fengniao.money import daxie, pct, to_fen
    sub = sum(to_fen(r[6].replace("¥", "")) for r in rows)
    mg = pct(sub, Decimal("0.08"))
    pre = sub + mg
    tax = pct(pre, Decimal("0.06"))
    return sub, mg, pre, tax, pre + tax, daxie(pre + tax)


def write_xlsx(rows, foot, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "报价"
    ws["A1"] = "XX 文化传播有限公司  活动搭建报价单"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "客户：江岸 AI 创新大赛组委会　　报价日期：2026-12-18"
    hdr1 = ["序号", "项目名称", "规格", "材质", "单位", "数量", "金额", None, "备注"]
    hdr2 = [None, None, None, None, None, None, "单价", "合价", None]
    ws.append([])
    ws.append(hdr1)
    ws.append(hdr2)
    ws.merge_cells("G4:H4")
    for c in "ABCDEFI":
        ws.merge_cells(f"{c}4:{c}5")
    for i, r in enumerate(rows, 1):
        ws.append([i, r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7]])
    for label, val in foot:
        ws.append([None, label, None, None, None, None, None, val, None])
    for col, w in zip("ABCDEFGHI", (5, 14, 14, 14, 7, 7, 11, 12, 10)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=4, max_row=5):
        for c in row:
            c.alignment = Alignment(horizontal="center")
            c.font = Font(bold=True)
    wb.save(path)


def main():
    from fengniao.money import fen_to_yuan

    y = lambda f: f"¥{fen_to_yuan(f):,.2f}"  # noqa: E731
    rows = clean_rows()
    sub, mg, pre, tax, tot, dx = totals(rows)
    # clean CSV in GBK
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["序号", "项目名称", "规格", "材质", "单位", "数量", "单价", "合价", "备注"])
    for i, r in enumerate(rows, 1):
        w.writerow([i] + r)
    for label, val in (("小计", y(sub)), ("管理费（8%）", y(mg)), ("不含税合计", y(pre)), ("税金（6%）", y(tax)), ("价税合计", y(tot)),
                       ("大写", "人民币" + dx)):
        w.writerow(["", label, "", "", "", "", "", val, ""])
    (OUT / "外部版式报价单.csv").write_bytes(buf.getvalue().encode("gb18030"))

    # 6 deliberate errors
    bad = clean_rows()
    answers = []
    bad[3][6] = "¥520.00"; answers.append("H9 易拉宝合价：4 × 120 = 480.00，写成 520.00")
    bad[6][1] = "1.2m×1.5m"; answers.append("C12 地贴规格改成 1.2m×1.5m，面积 1.80㎡，合价应为 162.00（表里仍按 1.44㎡）")
    bad[11][5] = "¥18.00"; bad[11][6] = "¥2,700.00"; answers.append("G17 会议椅单价 18.00，价格表为 15.00")
    del bad[[r[0] for r in bad].index("茶歇台")]; answers.append("漏项：茶歇台（点位清单有 2 张）")
    sub_b = sum(int(round(float(r[6].replace("¥", "").replace(",", "")) * 100)) for r in bad)
    from decimal import Decimal

    from fengniao.money import daxie, pct
    mg_b = pct(sub_b, Decimal("0.08"))
    pre_b = sub_b + mg_b
    tax_b = pct(pre_b, Decimal("0.13")); answers.append("税金按 13% 算，应为 6%")
    tot_b = pre_b + tax_b
    dx_b = daxie(tot_b)
    k = next(i for i, ch in enumerate(dx_b) if ch in qc.SWAP and i > 2)
    dx_b = dx_b[:k] + qc.SWAP[dx_b[k]] + dx_b[k + 1:]
    answers.append("大写金额写错一个字，与小写价税合计不符")
    foot = [("小计", y(sub_b)), ("管理费（8%）", y(mg_b)), ("不含税合计", y(pre_b)), ("税金（13%）", y(tax_b)), ("价税合计", y(tot_b)),
            ("大写：人民币" + dx_b, None)]
    write_xlsx(bad, foot, OUT / "外部版式报价单_含错.xlsx")
    (OUT / "外部版式报价单_答案.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), "utf-8")

    # per-point list of the demo project
    p = store.load("demo-saig-hall")
    lines = ["点位编号,名称,数量,区域"] + [f"{x['code']},{x['name']},{x['qty']},{x['zone']}" for x in p["points"]]
    lines += [f",{e['name']},{e['qty']},{e['zone']}" for e in p.get("extras", [])]
    (OUT / "点位清单_示例.csv").write_text("\n".join(lines) + "\n", "utf-8-sig")

    q, key = qc.inject(p["quote"], 5, seed=2026)
    (OUT / "考题_随机改错5处.xlsx").write_bytes(qc.quote_bytes(q, p["brief"]["title"], p["venue"]["name"], p["brief"].get("date", "")))
    (OUT / "考题_答案.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), "utf-8")
    print("samples ->", OUT)


if __name__ == "__main__":
    main()
