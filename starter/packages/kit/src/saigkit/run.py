"""启动一道题：``python -m saigkit.run 07``（题号或目录名都行）。"""

from __future__ import annotations

import argparse
import logging
import sys

import uvicorn

from saigkit.order import Order
from saigkit.paths import repo_root
from saigkit.settings import get_settings


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("order", help="题号或目录名，如 07 或 07-trace")
    parser.add_argument("--reload", action="store_true", help="改代码后自动重启（开发用）")
    parser.add_argument("--host", default=None, help="监听地址；手机扫码联调或容器里用 0.0.0.0")
    args = parser.parse_args(argv)

    try:
        order = Order.find(args.order)
    except LookupError as exc:
        sys.exit(str(exc))

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(
        f"{order.package}.main:app",
        app_dir=str(order.backend_dir),
        host=args.host or get_settings().host,
        port=order.port,
        reload=args.reload,
        reload_dirs=[str(order.backend_dir), str(repo_root() / "packages" / "kit" / "src")],
    )


if __name__ == "__main__":
    main()
