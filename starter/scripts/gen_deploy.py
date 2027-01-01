"""按 orders/ 下现有的题，生成部署文件 deploy/compose.yaml、deploy/caddy/Caddyfile 和作品目录页。

    uv run python scripts/gen_deploy.py           # 生成
    uv run python scripts/gen_deploy.py --check   # 只检查是否最新（自动检查里用）

线上每题一个容器，Caddy 在前面按路径分流：http://服务器/07-trace/ 。
有域名时在 competition.toml 里填 site_address，这里会改用域名并放开 443 端口，Caddy 自动申请证书。
模板示例题只在还没有别的题时才部署，不会出现在正式的作品目录里。
"""

from __future__ import annotations

import html
import sys
from pathlib import Path

from _common import ROOT, Order, all_orders, read_toml, real_orders, service_name

DEPLOY = ROOT / "deploy"
HEADER = "# 由 scripts/gen_deploy.py 生成，不要手改。\n"


def compose(orders: list[Order], https: bool) -> str:
    services = "".join(
        f"""
  {service_name(o)}:
    <<: *app
    command: ["{o.slug}"]
    environment:
      ROOT_PATH: /{o.slug}
"""
        for o in orders
    )
    depends = "".join(f"      - {service_name(o)}\n" for o in orders)
    ports = '      - "80:80"\n' + ('      - "443:443"\n' if https else "")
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
{ports}    volumes:
      - ./caddy:/etc/caddy:ro
      - ./site:/srv:ro
      - ../caddy-data:/data
    depends_on:
{depends}{services}"""


def caddyfile(orders: list[Order], address: str) -> str:
    routes = "".join(
        f"""
	redir /{o.slug} /{o.slug}/
	handle_path /{o.slug}/* {{
		reverse_proxy {service_name(o)}:{o.port} {{
			flush_interval -1
		}}
	}}
"""
        for o in orders
    )
    return f"""{HEADER}{address} {{
	encode gzip
	request_body {{
		max_size 20MB
	}}
{routes}
	handle {{
		root * /srv
		file_server
	}}
}}
"""


def index_page(orders: list[Order]) -> str:
    items = "\n".join(
        f'      <li><a href="{html.escape(o.slug)}/"><span>#{html.escape(o.number)}</span>'
        f" {html.escape(o.title)}</a></li>"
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


def render() -> dict[Path, str]:
    orders = real_orders() or all_orders()
    address = str(read_toml(ROOT / "competition.toml").get("site_address", "")).strip()
    return {
        DEPLOY / "compose.yaml": compose(orders, https=bool(address)),
        DEPLOY / "caddy" / "Caddyfile": caddyfile(orders, address or ":80"),
        DEPLOY / "site" / "index.html": index_page(orders),
    }


def main() -> None:
    files = render()
    if "--check" in sys.argv:
        stale = [p for p, text in files.items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if stale:
            names = "、".join(str(p.relative_to(ROOT)) for p in stale)
            sys.exit(f"部署文件不是最新的：{names}。请运行 uv run python scripts/gen_deploy.py")
        return
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"已生成 {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
