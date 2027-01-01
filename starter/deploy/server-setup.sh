#!/usr/bin/env bash
# 新买的云服务器（Ubuntu 22.04/24.04）上跑一次：装 Docker，建部署目录。
#   ssh root@服务器 'bash -s' < deploy/server-setup.sh
set -euo pipefail

if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
mkdir -p /opt/saig/deploy /opt/saig/data
chown 1000:1000 /opt/saig/data   # 容器里的程序以 uid 1000 运行，要能写数据库
echo "完成。接下来："
echo "  1. 把大模型配置写到 /opt/saig/.env（格式见仓库里的 .env.example）"
echo "  2. 在 GitHub 仓库的 Settings → Secrets 里填 DEPLOY_HOST、DEPLOY_USER、DEPLOY_SSH_KEY"
echo "  3. 推送到 main，等自动部署跑完，打开 http://服务器地址/"
