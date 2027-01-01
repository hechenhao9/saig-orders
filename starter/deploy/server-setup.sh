#!/usr/bin/env bash
# 新买的云服务器（Ubuntu 22.04/24.04）上跑一次：装 Docker，建部署目录，内存小就加交换分区。
#   ssh root@服务器 'bash -s' < deploy/server-setup.sh
# 内地服务器访问 Docker 官方源经常失败，脚本会自动改用阿里云的镜像源。
#
# 规格参考：每道题一个容器，空闲时约占 80–120MB 内存。10 道题以内 2 核 4G 够用，再多选 8G。
# 买完记得在云厂商控制台的“安全组 / 防火墙”里放行 80 和 443 端口，否则外面打不开。
set -euo pipefail

if ! command -v docker >/dev/null; then
  if ! curl -fsSL --max-time 20 https://get.docker.com -o /tmp/get-docker.sh; then
    echo "访问不了 Docker 官方安装脚本，改用阿里云镜像源安装"
    apt-get update
    apt-get install -y ca-certificates curl
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://mirrors.aliyun.com/docker-ce/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    . /etc/os-release
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://mirrors.aliyun.com/docker-ce/linux/ubuntu $VERSION_CODENAME stable" \
      > /etc/apt/sources.list.d/docker.list
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
  else
    sh /tmp/get-docker.sh --mirror Aliyun || sh /tmp/get-docker.sh
  fi
fi
docker compose version >/dev/null   # 没有 compose 插件就在这里停下
command -v rsync >/dev/null || apt-get install -y rsync   # 自动部署用它传文件

# 内存不到 4G 又没有交换分区时加 2G，免得题多了被系统杀进程
if [ "$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)" -lt 3800 ] && [ "$(swapon --noheadings | wc -l)" -eq 0 ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "已加 2G 交换分区"
fi

mkdir -p /opt/saig/incoming /opt/saig/data /opt/saig/caddy-data
chown 1000:1000 /opt/saig/data   # 容器里的程序以 uid 1000 运行，要能写数据库
echo "完成。接下来："
echo "  1. 把大模型配置写到 /opt/saig/.env（格式见仓库里的 .env.example），并 chmod 600 /opt/saig/.env"
echo "  2. 云厂商控制台放行 80、443 端口"
echo "  3. 在 GitHub 仓库的 Settings → Secrets 里填 DEPLOY_HOST、DEPLOY_USER、DEPLOY_SSH_KEY，Variables 里设 DEPLOY_ENABLED=true"
echo "  4. 推送到 main，等自动检查和自动部署跑完，打开 http://服务器地址/"
