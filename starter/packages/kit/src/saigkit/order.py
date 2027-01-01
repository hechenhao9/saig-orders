"""一道题的基本信息，读自 orders/<目录>/order.toml。"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from saigkit.paths import repo_root


@dataclass(frozen=True, slots=True)
class Order:
    slug: str  # 目录名，如 "07-trace"
    number: str  # 题号，如 "07"
    title: str
    port: int
    root: Path

    @property
    def backend_dir(self) -> Path:
        return self.root / "backend"

    @property
    def frontend_dist(self) -> Path:
        return self.root / "frontend" / "dist"

    @classmethod
    def load(cls, root: Path) -> Order:
        with (root / "order.toml").open("rb") as fh:
            meta = tomllib.load(fh)
        return cls(
            slug=root.name,
            number=str(meta["number"]),
            title=str(meta["title"]),
            port=int(meta["port"]),
            root=root,
        )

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
