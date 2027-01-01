"""按 orders/ 下现有的题，生成部署文件 deploy/compose.yaml、deploy/Caddyfile 和首页。

    uv run python scripts/gen_deploy.py           # 生成
    uv run python scripts/gen_deploy.py --check   # 只检查是否最新（自动检查里用）

线上每题一个容器，Caddy 在前面按路径分流：http://服务器/07-trace/ 。
"""

from __future__ import annotations

import html
import sys

from _common import ROOT, OrderInfo, load_orders

DEPLOY = ROOT / "deploy"
HEADER = "# 由 scripts/gen_deploy.py 生成，不要手改。\n"


def compose(orders: list[OrderInfo]) -> str:
    services = "".join(
        f"""
  {o.service}:
    <<: *app
    command: ["{o.slug}"]
"""
        for o in orders
    )
    depends = "".join(f"      - {o.service}\n" for o in orders)
    return f"""{HEADER}# 服务器上：docker compose -f deploy/compose.yaml up -d
x-app: &app
  image: saig-app:latest
  build:
    context: ..
    dockerfile: deploy/Dockerfile
  restart: unless-stopped
  env_file:
    - path: ../.env
      required: false
  volumes:
    - ../data:/app/data

services:
  caddy:
    image: caddy:2-alpine
    restart: unless-stopped
    ports:
      - "80:80"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - ./site:/srv:ro
    depends_on:
{depends}{services}"""


def caddyfile(orders: list[OrderInfo]) -> str:
    routes = "".join(
        f"""
	redir /{o.slug} /{o.slug}/
	handle_path /{o.slug}/* {{
		reverse_proxy {o.service}:{o.port} {{
			flush_interval -1
		}}
	}}
"""
        for o in orders
    )
    return f"""{HEADER}# 有域名后把第一行的 :80 换成域名，Caddy 会自动申请 HTTPS 证书（同时在 compose.yaml 里放开 443 端口）。
:80 {{
	encode gzip
{routes}
	handle {{
		root * /srv
		file_server
	}}
}}
"""


def index_page(orders: list[OrderInfo]) -> str:
    items = "\n".join(
        f'      <li><a href="{o.slug}/"><span>#{html.escape(o.number)}</span> {html.escape(o.title)}</a></li>'
        for o in orders
    )
    return f"""<!doctype html>
<!-- 由 scripts/gen_deploy.py 生成，不要手改。 -->
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>作品目录</title>
    <style>
      :root {{ color-scheme: light dark; }}
      body {{ max-width: 640px; margin: 0 auto; padding: 2rem 1rem; font: 16px/1.6 system-ui, "PingFang SC", "Microsoft YaHei", sans-serif; }}
      ul {{ list-style: none; padding: 0; display: grid; gap: .5rem; }}
      a {{ display: block; padding: .75rem 1rem; border: 1px solid color-mix(in srgb, currentcolor 20%, transparent); border-radius: 10px; color: inherit; text-decoration: none; }}
      span {{ opacity: .6; margin-right: .5rem; font-variant-numeric: tabular-nums; }}
    </style>
  </head>
  <body>
    <h1>作品目录</h1>
    <ul>
{items}
    </ul>
  </body>
</html>
"""


def main() -> None:
    orders = load_orders()
    files = {
        DEPLOY / "compose.yaml": compose(orders),
        DEPLOY / "Caddyfile": caddyfile(orders),
        DEPLOY / "site" / "index.html": index_page(orders),
    }
    if "--check" in sys.argv:
        stale = [p for p, text in files.items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if stale:
            names = "、".join(str(p.relative_to(ROOT)) for p in stale)
            sys.exit(f"部署文件不是最新的：{names}。请运行 uv run python scripts/gen_deploy.py")
        return
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"已生成 {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
