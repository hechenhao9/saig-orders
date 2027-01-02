"""上线后冒烟检查：逐题访问页面、健康检查、大模型配置和一个业务接口。

    uv run python scripts/smoke.py http://服务器地址

部署流程最后一步会自动跑；比赛时每次上线后、去导师席演示前也手动跑一遍。
大模型没配好算不通过：评委打开看到“AI 未配置”比打不开还糟。加 --allow-no-ai 可以放过这一项。
"""

from __future__ import annotations

import argparse
import sys

import httpx
from _common import Order, all_orders, real_orders


def problems(http: httpx.Client, base: str, order: Order, require_ai: bool) -> list[str]:
    url = f"{base}/{order.slug}/"
    found = []
    page = http.get(url)
    if page.status_code != 200 or '<div id="root">' not in page.text:
        found.append(f"页面 {page.status_code}")
    health = http.get(url + "api/health")
    if health.status_code != 200 or health.json().get("order") != order.slug:
        found.append(f"健康检查 {health.status_code}")
    if http.get(url + "openapi.json").status_code != 200:
        found.append("接口文档打不开")
    if require_ai and not http.get(url + "api/ai/status").json().get("configured"):
        found.append("大模型没有配置（服务器上缺 .env？）")
    if order.smoke_path and (status := http.get(url + order.smoke_path).status_code) != 200:
        found.append(f"{order.smoke_path} 返回 {status}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("base", help="线上地址，如 http://1.2.3.4")
    parser.add_argument("--allow-no-ai", action="store_true", help="大模型没配置也算通过")
    args = parser.parse_args()

    failed = []
    with httpx.Client(timeout=15, follow_redirects=True) as http:
        for order in real_orders() or all_orders():
            try:
                found = problems(http, args.base.rstrip("/"), order, not args.allow_no_ai)
            except (httpx.HTTPError, ValueError) as exc:
                found = [f"{type(exc).__name__}: {exc}"]
            print(f"{'✗' if found else '✓'} {order.slug}  {'；'.join(found) or '正常'}")
            if found:
                failed.append(order.slug)
    if failed:
        sys.exit("没通过：" + "、".join(failed))


if __name__ == "__main__":
    main()
