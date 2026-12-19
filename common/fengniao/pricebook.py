"""企业物料库（价格表）导入 / 导出 / 版本备份（#26 出报价、#27 核对共用同一张）。

- 导出：价格表.xlsx（编号、名称、类别、单位、单价、材质工艺、印刷、出血、备注；末尾两行管理费率、税率）
- 导入：公司自己的 Excel（.xlsx）或 CSV（UTF-8 / GB18030 / UTF-16 都行），表头位置和列顺序不限，
  按列名认「编号 / 名称 / 单位 / 单价」等；同编号更新、新编号追加，原有但表里没有的行默认保留（可选整表替换）。
- 每次保存前自动备份上一版（data/fengniao/prices_versions/，保留 20 版），可以一键恢复。
"""
from __future__ import annotations

import io
import json
import re
import time

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from . import catalog
from .money import D

VER = catalog.DATA / "prices_versions"
COLS = [("code", "编号", 10), ("name", "名称", 22), ("kind", "类别代码", 12), ("unit", "单位", 8), ("price", "单价（元）", 12),
        ("material", "材质 / 工艺", 34), ("print", "印刷方式", 10), ("bleed_mm", "出血（mm）", 10), ("note", "备注", 28)]
ALIASES = {
    "code": ["编号", "物料编号", "编码", "代码", "sku", "货号", "项目编号"],
    "name": ["名称", "物料名称", "项目名称", "品名", "项目", "物料"],
    "kind": ["类别代码", "类别", "kind"],
    "unit": ["单位", "计量单位"],
    "price": ["单价", "含税单价", "价格", "单价元", "报价单价"],
    "material": ["材质", "材质工艺", "工艺", "规格材质", "材料"],
    "print": ["印刷方式", "印刷"],
    "bleed_mm": ["出血", "出血mm"],
    "note": ["备注", "说明"],
}


def _n(s) -> str:
    return re.sub(r"[\s（）()/：:\-_·]|元", "", str(s or "")).lower()


def export_xlsx(prices: dict | None = None) -> bytes:
    prices = prices or catalog.load_prices()
    wb = Workbook()
    ws = wb.active
    ws.title = "物料库"
    ws.append([prices.get("title") or "物料库 / 价格表"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"导出时间 {time.strftime('%Y-%m-%d %H:%M')}；改完直接在 #27「价格表」里导入即可"])
    ws.append([c[1] for c in COLS])
    for i, c in enumerate(COLS, 1):
        ws.cell(3, i).font = Font(bold=True)
        ws.cell(3, i).fill = PatternFill("solid", fgColor="DBEAFE")
        ws.column_dimensions[chr(64 + i)].width = c[2]
    for it in prices["items"]:
        ws.append([float(D(it[k])) if k == "price" else it.get(k) for k, _, _ in COLS])
    ws.append([])
    ws.append(["管理费率", float(D(prices.get("mgmt_rate", "0")))])
    ws.append(["税率", float(D(prices.get("tax_rate", "0")))])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_file(data: bytes, filename: str = "") -> dict:
    """读公司的价格表文件，返回 {items, mgmt_rate?, tax_rate?, header_row, sheet}。"""
    from .quote_check import read_grid

    sheets, _ = read_grid(data, filename)
    best = None
    for name, grid in sheets:
        for r, row in enumerate(grid[:30]):
            roles = {}
            for c, v in enumerate(row):
                nv = _n(v)
                if not nv:
                    continue
                for key, al in ALIASES.items():
                    if key not in roles and any(nv == _n(a) or (len(_n(a)) >= 2 and nv.startswith(_n(a))) for a in al):
                        roles[key] = c
                        break
            if {"name", "unit", "price"} <= set(roles) and (best is None or len(roles) > len(best[2])):
                best = (name, r, roles, grid)
    if not best:
        raise ValueError("没找到表头：至少要有「名称」「单位」「单价」三列（列名可以叫 物料名称 / 计量单位 / 含税单价 等）")
    name, hr, roles, grid = best
    items, rates, seen = [], {}, set()
    for row in grid[hr + 1:]:
        cell = lambda k: (row[roles[k]] if k in roles and roles[k] < len(row) else None)  # noqa: E731
        first = _n(row[0] if row else "")
        if first in ("管理费率", "管理费") and len(row) > 1:
            rates["mgmt_rate"] = row[1]
            continue
        if first in ("税率", "增值税率", "税点") and len(row) > 1:
            rates["tax_rate"] = row[1]
            continue
        nm, unit, price = cell("name"), cell("unit"), cell("price")
        if not nm or price in (None, ""):
            continue
        try:
            p = D(str(price).replace(",", "").replace("¥", "").replace("元", "").strip())
        except Exception:
            raise ValueError(f"「{nm}」的单价「{price}」不是数字") from None
        if p < 0:
            raise ValueError(f"「{nm}」的单价是负数")
        code = str(cell("code") or "").strip() or None
        it = {"code": code, "name": str(nm).strip(), "unit": str(unit or "项").strip(), "price": f"{p:.2f}",
              "kind": str(cell("kind") or "").strip() or None, "material": str(cell("material") or "").strip(),
              "print": str(cell("print") or "").strip() or None, "note": str(cell("note") or "").strip()}
        b = cell("bleed_mm")
        it["bleed_mm"] = int(float(b)) if b not in (None, "") and re.fullmatch(r"\d+(\.\d+)?", str(b)) else 0
        if it["code"] in seen:
            raise ValueError(f"编号 {it['code']} 重复出现")
        seen.add(it["code"])
        items.append(it)
    if not items:
        raise ValueError("表头下面没有读到任何物料行")
    out = {"items": items, "header_row": hr + 1, "sheet": name}
    for k, v in rates.items():
        s = str(v).strip().rstrip("%")
        val = D(s) / 100 if "%" in str(v) or D(s) > 1 else D(s)
        out[k] = f"{val:.4f}".rstrip("0").rstrip(".")
    return out


def merge(current: dict, imported: dict, replace: bool = False) -> tuple[dict, dict]:
    """同编号（或同名称）更新，新的追加；replace=True 时只留导入的行。返回 (新价格表, 变更摘要)。"""
    cur = json.loads(json.dumps(current))
    by_code = {it["code"]: it for it in cur["items"]}
    by_name = {it["name"]: it for it in cur["items"]}
    changed, added, kept = [], [], []
    new_items = []
    used = set()
    n = 0
    for it in imported["items"]:
        old = by_code.get(it["code"]) if it["code"] else None
        old = old or by_name.get(it["name"])
        if old:
            row = dict(old)
            for k in ("name", "unit", "price", "material", "print", "note", "bleed_mm"):
                if it.get(k) not in (None, ""):
                    row[k] = it[k]
            if it.get("kind"):
                row["kind"] = it["kind"]
            if D(old["price"]) != D(row["price"]):
                changed.append(f"{row['name']} {old['price']} → {row['price']} 元/{row['unit']}")
            used.add(old["code"])
        else:
            n += 1
            code = it["code"] or f"ZD{n:03d}"
            while code in by_code or code in [x["code"] for x in new_items]:
                n += 1
                code = f"ZD{n:03d}"
            row = {**it, "code": code, "kind": it.get("kind") or f"custom_{code}"}
            added.append(f"{row['name']} {row['price']} 元/{row['unit']}")
        new_items.append(row)
    if not replace:
        for it in cur["items"]:
            if it["code"] not in used:
                kept.append(it["name"])
                new_items.append(it)
    cur["items"] = new_items
    for k in ("mgmt_rate", "tax_rate"):
        if imported.get(k):
            cur[k] = imported[k]
    return cur, {"changed": changed, "added": added, "kept": len(kept) if not replace else 0,
                 "removed": [] if not replace else [it["name"] for it in current["items"] if it["code"] not in used]}


def backup(note: str = "") -> str | None:
    p = catalog.DATA / "prices.json"
    raw = p.read_bytes() if p.exists() else json.dumps(catalog.load_prices(), ensure_ascii=False, indent=2).encode()
    VER.mkdir(parents=True, exist_ok=True)
    stem = time.strftime("%Y%m%d-%H%M%S") + (f"_{re.sub(r'[^0-9A-Za-z一-龥]+', '', note)[:12]}" if note else "")
    name, k = stem + ".json", 1
    while (VER / name).exists():
        k += 1
        name = f"{stem}-{k}.json"
    (VER / name).write_bytes(raw)
    for old in sorted(VER.glob("*.json"))[:-20]:
        old.unlink()
    return name


def versions() -> list[dict]:
    if not VER.exists():
        return []
    out = []
    for f in sorted(VER.glob("*.json"), reverse=True):
        try:
            d = json.loads(f.read_text("utf-8"))
            out.append({"name": f.name, "items": len(d.get("items", [])), "ts": f.stat().st_mtime})
        except Exception:
            continue
    return out


def restore(name: str) -> dict:
    f = VER / name
    if "/" in name or "\\" in name or not f.exists():
        raise FileNotFoundError(name)
    backup("恢复前")
    data = json.loads(f.read_text("utf-8"))
    return catalog.save_prices(data)
