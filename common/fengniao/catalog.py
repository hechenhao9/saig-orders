"""Example price list (示例价格表, 自拟) and the material catalogue every order of the workbench shares.

Prices live in data/fengniao/prices.json once edited in the app; this file only holds the defaults.
Each `kind` is one kind of point/material that the planner places and the quote prices.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "fengniao"

# unit: ㎡ = priced by printed/built area; others by count.
# print: which print process the face goes to (None = not a printed item) -> drives bleed & DPI in #29.
DEFAULT_PRICES = [
    # code, kind, name, unit, price(元), material, print, bleed_mm, note
    ("BJB", "backdrop", "主背景板", "㎡", "85.00", "桁架 + 550g 喷绘布（含搭建）", "喷绘", 50, "按画面面积计"),
    ("WT", "stage", "舞台", "㎡", "120.00", "钢架舞台 + 灰色地毯，台高 400–600mm", None, 0, "按台面面积计"),
    ("QDQ", "signwall", "签到拍照墙", "㎡", "85.00", "桁架 + 550g 喷绘布（含搭建）", "喷绘", 50, "按画面面积计"),
    ("YLB", "rollup", "易拉宝", "个", "120.00", "PP 背胶写真 + 铝合金易拉宝架 800×2000", "写真", 3, ""),
    ("XZJ", "xbanner", "门型展架", "个", "150.00", "PP 写真 + 门型铁架 800×1800", "写真", 3, ""),
    ("ZYP", "guide", "指引牌", "个", "180.00", "5mm KT 板双面写真 + 铁艺立架 600×1600", "写真", 3, ""),
    ("DT", "floor", "地贴", "㎡", "90.00", "PVC 防滑地贴（覆哑膜）", "写真", 3, "按画面面积计"),
    ("DQ", "flag", "吊旗", "个", "35.00", "双面写真吊旗 600×900 + 挂杆", "写真", 3, ""),
    ("ZK", "tablecard", "桌卡", "个", "8.00", "300g 铜版纸双面印刷 + 亚克力座 200×100", "印刷", 3, ""),
    ("XP", "badge", "嘉宾证", "个", "6.00", "300g 铜版纸 + 卡套挂绳 90×130", "印刷", 3, ""),
    ("QDT", "desk", "签到台", "张", "150.00", "1800×600 长条桌 + 台布裙边", None, 0, ""),
    ("ZY", "seats", "会议椅", "把", "15.00", "软包会议椅租赁（含椅套）", None, 0, ""),
    ("YZ", "round", "宴会圆桌", "张", "120.00", "直径 1800 圆桌 + 台布（10 人位）", None, 0, ""),
    ("JT", "podium", "讲台", "个", "300.00", "木质讲台（含麦克风位）", None, 0, ""),
    ("YX", "speaker", "音响", "组", "900.00", "15 寸全频音箱 + 支架（一侧一组）", None, 0, ""),
    ("DG", "light", "灯光架", "组", "1200.00", "灯光立架 + 4 盏 LED 帕灯", None, 0, ""),
    ("LY", "roadguide", "路引", "个", "80.00", "铁艺花柱路引（含仿真花）", None, 0, ""),
    ("HT", "carpet", "红毯", "㎡", "25.00", "一次性展览地毯", None, 0, "按铺设面积计"),
    ("CX", "tea", "茶歇台", "张", "200.00", "1800×600 长桌 + 台布 + 茶歇器具", None, 0, ""),
    ("SJ", "design", "设计费", "项", "3000.00", "主视觉 + 延展物料设计", None, 0, ""),
    ("RG", "labor", "搭建撤场人工", "工日", "400.00", "搭建 + 撤场", None, 0, "按工日计"),
    ("YS", "transport", "运输", "车次", "600.00", "4.2 米厢式货车市内往返", None, 0, ""),
]
DEFAULT_RATES = {"mgmt_rate": "0.08", "tax_rate": "0.06"}  # 管理费 8%，增值税 6%（现代服务）


def defaults() -> dict:
    items = [dict(code=c, kind=k, name=n, unit=u, price=p, material=m, print=pr, bleed_mm=b, note=no)
             for c, k, n, u, p, m, pr, b, no in DEFAULT_PRICES]
    return {"items": items, **DEFAULT_RATES, "currency": "CNY", "title": "蜂鸟创意 · 活动布置示例价格表（自拟，可修改）"}


def load_prices() -> dict:
    p = DATA / "prices.json"
    if p.exists():
        try:
            data = json.loads(p.read_text("utf-8"))
            if data.get("items"):
                return data
        except json.JSONDecodeError:
            pass
    return defaults()


def save_prices(data: dict) -> dict:
    from .money import D

    for it in data.get("items", []):
        D(it["price"])  # raises on garbage
        if not it.get("code") or not it.get("name") or not it.get("unit"):
            raise ValueError("每一行都要有编号、名称和单位")
    D(data.get("mgmt_rate", "0"))
    D(data.get("tax_rate", "0"))
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "prices.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return data


def reset_prices() -> dict:
    p = DATA / "prices.json"
    if p.exists():
        p.unlink()
    return defaults()


def by_kind(prices: dict | None = None) -> dict:
    prices = prices or load_prices()
    return {it["kind"]: it for it in prices["items"]}


def by_code(prices: dict | None = None) -> dict:
    prices = prices or load_prices()
    return {it["code"]: it for it in prices["items"]}


def copy_prices(prices):
    return copy.deepcopy(prices)
