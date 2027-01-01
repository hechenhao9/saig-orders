"""一道题的基本信息，读自 orders/<目录>/order.toml。后端、脚本、部署文件都从这里取，不各抄一份。"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from saigkit.paths import repo_root

TEMPLATE_SLUG = "00-starter"


@dataclass(frozen=True, slots=True)
class Order:
    slug: str  # 目录名，如 "07-trace"
    number: str  # 题号，如 "07"
    title: str
    port: int
    root: Path
    mentor: str = ""
    grade: str = ""  # S / A / B / C
    smoke_path: str = ""  # 上线冒烟时额外访问的一个业务接口，如 "api/tickets"

    @property
    def package(self) -> str:
        """后端的 Python 包名。每题不同（order07），这样所有题的测试和类型检查可以一起跑。"""
        return f"order{self.number}"

    @property
    def backend_dir(self) -> Path:
        return self.root / "backend"

    @property
    def frontend_dist(self) -> Path:
        return self.root / "frontend" / "dist"

    @property
    def is_template(self) -> bool:
        return self.slug == TEMPLATE_SLUG

    @classmethod
    def load(cls, root: Path) -> Order:
        path = root / "order.toml"
        with path.open("rb") as fh:
            meta = tomllib.load(fh)
        try:
            return cls(
                slug=root.name,
                number=str(meta["number"]),
                title=str(meta["title"]),
                port=int(meta["port"]),
                root=root,
                mentor=str(meta.get("mentor", "")),
                grade=str(meta.get("grade", "")),
                smoke_path=str(meta.get("smoke_path", "")),
            )
        except KeyError as missing:
            raise ValueError(f"{path} 缺少 {missing}") from None

    @classmethod
    def find(cls, key: str) -> Order:
        """按题号（"7"、"07"）或目录名（"07-trace"）找题。"""
        for order in all_orders():
            if key in (order.slug, order.number, order.number.lstrip("0") or "0"):
                return order
        known = "、".join(o.slug for o in all_orders()) or "（还没有题）"
        raise LookupError(f"没有这道题：{key}。现有：{known}")


def all_orders() -> list[Order]:
    folder = repo_root() / "orders"
    return [Order.load(p.parent) for p in sorted(folder.glob("*/order.toml"))]


def real_orders() -> list[Order]:
    """除模板示例之外的题。"""
    return [o for o in all_orders() if not o.is_template]
