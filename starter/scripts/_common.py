"""脚本共用的小工具。脚本都从仓库根目录运行：``uv run python scripts/xxx.py``。"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import Any

from saigkit.order import TEMPLATE_SLUG, Order, all_orders, real_orders

ROOT = Path(__file__).resolve().parents[1]
ORDERS = ROOT / "orders"
TEMPLATE = ORDERS / TEMPLATE_SLUG

# 中文 Windows 上，输出被管道接走时默认按 GBK 编码，遇到 ✓ ✗ 这类字符会直接崩。统一成 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def find_order(key: str) -> Order:
    """按题号或目录名找题；找不到就带着现有题目列表退出。"""
    try:
        return Order.find(key)
    except LookupError as exc:
        sys.exit(str(exc))


def service_name(order: Order) -> str:
    """容器服务名：只含小写字母、数字、短横线。"""
    return f"o{order.slug}"


__all__ = [
    "ORDERS",
    "ROOT",
    "TEMPLATE",
    "Order",
    "all_orders",
    "find_order",
    "read_toml",
    "real_orders",
    "service_name",
]
