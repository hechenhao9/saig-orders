"""运营用：看有哪些异议在等人工处理，并裁定其中一张。

    uv run python orders/11-errand/tools/resolve_dispute.py                       # 列出来
    uv run python orders/11-errand/tools/resolve_dispute.py <单号> release         # 放款给接单人
    uv run python orders/11-errand/tools/resolve_dispute.py <单号> refund          # 退回发起人

要先在服务那边设好环境变量 ERRAND_OPERATOR_TOKEN（运营口令；不设就没有这个入口），这里用同一个变量读它。
裁定会写进这张单的结束原因和双方的流水里，和普通放款、退款走的是同一段代码。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="人工处理有异议的互助单")
    parser.add_argument("errand", nargs="?", help="单号；不写就只列出等处理的")
    parser.add_argument("outcome", nargs="?", choices=["release", "refund"])
    parser.add_argument("--site", default="http://127.0.0.1:8111", help="服务地址")
    args = parser.parse_args()
    token = os.environ.get("ERRAND_OPERATOR_TOKEN", "")
    if not token:
        print("先设置环境变量 ERRAND_OPERATOR_TOKEN（和服务那边的一样）", file=sys.stderr)
        return 2
    with httpx.Client(
        base_url=args.site, headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=15
    ) as http:
        if args.errand and args.outcome:
            reply = http.post(f"/api/ops/disputes/{args.errand}", json={"outcome": args.outcome})
        elif args.errand:
            parser.error("还要写怎么裁定：release 或 refund")
        else:
            reply = http.get("/api/ops/disputes")
    if reply.status_code != 200:
        print(f"没办成（{reply.status_code}）：{reply.text}", file=sys.stderr)
        return 1
    print(json.dumps(reply.json(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
