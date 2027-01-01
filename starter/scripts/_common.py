"""脚本共用的小工具。脚本都从仓库根目录运行：``uv run python scripts/xxx.py``。"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ORDERS = ROOT / "orders"
TEMPLATE = ORDERS / "00-starter"


def read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as fh:
        return tomllib.load(fh)


@dataclass(frozen=True, slots=True)
class OrderInfo:
    slug: str
    number: str
    title: str
    mentor: str
    grade: str
    port: int
    root: Path

    @property
    def service(self) -> str:
        """容器服务名：只含小写字母、数字、短横线。"""
        return f"o{self.slug}"


def load_orders(*, include_template: bool = True) -> list[OrderInfo]:
    orders = []
    for path in sorted(ORDERS.glob("*/order.toml")):
        if path.parent == TEMPLATE and not include_template:
            continue
        meta = read_toml(path)
        orders.append(
            OrderInfo(
                slug=path.parent.name,
                number=str(meta["number"]),
                title=str(meta["title"]),
                mentor=str(meta.get("mentor", "")),
                grade=str(meta.get("grade", "")),
                port=int(meta["port"]),
                root=path.parent,
            )
        )
    return orders
