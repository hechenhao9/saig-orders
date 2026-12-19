"""Build the #29 samples and the 10 finished PDFs.

  python orders/29-print-files/backend/make_samples.py

1. samples/designs/   10 design files (JPEG) drawn from the example project「2026 江岸 AI 创新大赛开幕式」
   (two of them already include bleed, the rest do not — both paths are exercised)
2. samples/尺寸表.xlsx  the size table (物料编号、名称、尺寸、出血、材质、工艺、数量、单双面、设计稿文件)
3. samples/问题示例/    a low-resolution design, a wrong-proportion design and a double-sided pair, with their own table
4. output/             the 10 print-ready PDFs + 校验报告.html / .csv, produced by the same engine the web page uses
"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Font, PatternFill  # noqa: E402

from fengniao import art, prepress, store  # noqa: E402

SAMPLES = HERE / "samples"
DESIGNS = SAMPLES / "designs"
PROBLEM = SAMPLES / "问题示例"
OUT = HERE / "output"
WITH_BLEED = {"DT-01", "XP-01"}  # these two designs are drawn with bleed included


def write_table(path: Path, rows: list[dict]):
    wb = Workbook()
    ws = wb.active
    ws.title = "尺寸表"
    ws.append(prepress.COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="CCFBF1")
    for r in rows:
        ws.append([r["item_no"], r["name"], r["w"], r["h"], r["bleed"], r["material"], r["process"], r["qty"],
                   "双面" if r["double"] else "单面", r.get("design", ""), r.get("has_bleed_txt", "自动"), "铺满裁切"])
    for col, w in zip("ABCDEFGHIJKL", (10, 14, 11, 11, 9, 34, 7, 7, 8, 26, 12, 11)):
        ws.column_dimensions[col].width = w
    wb.save(path)


def main():
    t0 = time.time()
    store.ensure_samples()
    p = store.load("demo-saig-hall")
    brief = p["brief"]
    rows = prepress.project_rows("demo-saig-hall")
    rows.append(prepress.normalize_row({"item_no": "YQH-01", "name": "邀请函", "w": 210, "h": 285, "bleed": 3,
                                        "material": "300g 珠光纸 双面印刷", "process": "印刷", "qty": 200, "double": True,
                                        "kind": "invite", "point_name": "邀请函"}))
    assert len(rows) == 10, len(rows)
    DESIGNS.mkdir(parents=True, exist_ok=True)
    designs = {}
    for r in rows:
        dpi = art.DPI_GEN[r["process"]]
        if r["item_no"] in WITH_BLEED:
            face = (r["w"] + 2 * r["bleed"], r["h"] + 2 * r["bleed"])
            r["has_bleed_txt"] = "是"
        else:
            face = (r["w"], r["h"])
        img = art.render(r.get("kind", ""), r.get("point_name", r["name"]), face, brief, dpi=dpi)
        f = DESIGNS / f"{r['item_no']}_{r['name']}.jpg"
        img.save(f, "JPEG", quality=88, optimize=True)
        r["design"] = f.name
        designs[r["item_no"]] = f
        print(f"  设计稿 {f.name}  {img.width}×{img.height}px  {f.stat().st_size // 1024} KB")
    write_table(SAMPLES / "尺寸表.xlsx", rows)

    # problem cases for the demo and the tests
    PROBLEM.mkdir(exist_ok=True)
    yl = next(r for r in rows if r["item_no"] == "YLB-01")
    xz = next(r for r in rows if r["item_no"] == "XZJ-01")
    zk = next(r for r in rows if r["item_no"] == "ZK-01")
    art.render(yl.get("kind", ""), yl["point_name"], (yl["w"], yl["h"]), brief, dpi=40).save(PROBLEM / "YLB-01_低分辨率.jpg", quality=88)
    art.render(xz.get("kind", ""), xz["point_name"], (800, 1200), brief, dpi=150).save(PROBLEM / "XZJ-01_比例不对.jpg", quality=88)
    art.render(zk.get("kind", ""), zk["point_name"], (zk["w"], zk["h"]), brief, dpi=300).save(PROBLEM / "ZK-01_正面.jpg", quality=88)
    back = dict(brief, title="嘉宾席 · 请对号入座")
    art.render(zk.get("kind", ""), zk["point_name"], (zk["w"], zk["h"]), back, dpi=300).save(PROBLEM / "ZK-01_背面.jpg", quality=88)
    write_table(PROBLEM / "尺寸表_问题示例.xlsx", [dict(yl, design="YLB-01_低分辨率.jpg"), dict(xz, design="XZJ-01_比例不对.jpg"),
                                                  dict(zk, design="ZK-01_正面.jpg")])

    # the 10 deliverable PDFs
    if OUT.exists():
        for f in OUT.iterdir():
            f.unlink()
    res = prepress.run_batch([{k: v for k, v in r.items() if k != "has_bleed_txt"} | {"has_bleed": r.get("has_bleed_txt", "自动")}
                              for r in rows], designs, OUT, "2026 江岸 AI 创新大赛开幕式 · 10 个印刷文件")
    ok = sum(r["verify"]["ok"] for r in res)
    size = sum(f.stat().st_size for f in OUT.glob("*.pdf"))
    for r in res:
        v = r["verify"]
        print(f"  {'✔' if v['ok'] else '✘'} {v['file']}  TrimBox {v['trim_mm']}  出血 {v['bleed_mm']}  {v['dpi']} dpi  {r['info']['bleed_note']}")
    print(f"{ok}/{len(res)} 通过，PDF 合计 {size / 1048576:.1f} MB，用时 {time.time() - t0:.1f} 秒")


if __name__ == "__main__":
    main()
