#!/usr/bin/env bash
# 在服务器上切换版本。由 .github/workflows/deploy.yml 调用，也可以手动跑：
#   bash /opt/saig/incoming/release.sh up        # 换成 incoming/ 里刚传上来的版本
#   bash /opt/saig/release.sh rollback           # 退回上一个版本（镜像和部署文件一起退）
set -euo pipefail
cd /opt/saig

compose() { docker compose -f deploy/compose.yaml "$@"; }

start() {
  compose up -d --no-build --remove-orphans
  # Caddy 的配置是挂载进去的，容器没重建时要让它重新读一遍；-T：没有终端也能执行
  sleep 2   # 刚启动的 Caddy 要一两秒才能接受指令
  compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile 2>/dev/null || compose restart caddy
}

case "${1:-}" in
  up)
    # 留好退路：上一个镜像和上一份部署文件
    if docker image inspect saig-app:latest >/dev/null 2>&1; then
      docker tag saig-app:latest saig-app:previous
    fi
    rm -rf deploy.previous
    if [ -d deploy ]; then cp -r deploy deploy.previous; fi

    gunzip -c incoming/bundle.tar.gz | docker load
    rm -rf deploy
    cp -r incoming/deploy deploy
    cp incoming/release.sh release.sh
    start
    rm -f incoming/bundle.tar.gz
    docker image prune -f >/dev/null
    ;;
  rollback)
    docker image inspect saig-app:previous >/dev/null 2>&1 || { echo "没有上一个版本可退"; exit 1; }
    [ -d deploy.previous ] || { echo "没有上一份部署文件可退"; exit 1; }
    docker tag saig-app:previous saig-app:latest
    rm -rf deploy
    cp -r deploy.previous deploy
    start
    echo "已退回上一个版本"
    ;;
  *)
    echo "用法：release.sh up | rollback"
    exit 2
    ;;
esac
