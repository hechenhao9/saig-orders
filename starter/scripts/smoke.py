"""上线后冒烟检查：逐题访问页面和健康检查接口。

    uv run python scripts/smoke.py http://服务器地址

部署流程最后一步会自动跑；比赛时每次上线后、去导师席演示前也手动跑一遍。
"""

from __future__ import annotations

import sys

import httpx
from _common import load_orders


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    base = sys.argv[1].rstrip("/")
    failed = []
    with httpx.Client(timeout=15, follow_redirects=True) as http:
        for order in load_orders():
            url = f"{base}/{order.slug}/"
            try:
                page = http.get(url)
                health = http.get(url + "api/health")
                ok = (
                    page.status_code == 200
                    and '<div id="root">' in page.text
                    and health.json().get("ok") is True
                )
            except (httpx.HTTPError, ValueError) as exc:
                ok = False
                print(f"✗ {url}  {type(exc).__name__}: {exc}")
            else:
                print(f"{'✓' if ok else '✗'} {url}  页面 {page.status_code}，接口 {health.status_code}")
            if not ok:
                failed.append(order.slug)
    if failed:
        sys.exit("没通过：" + "、".join(failed))


if __name__ == "__main__":
    main()
