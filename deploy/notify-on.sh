#!/bin/sh
# 开启邮件通知：SMN_ENABLED=true + 启动 Edge（模拟告警来源）。
#
# 用法（服务器 /opt/falljepa 下）：
#   sh deploy/notify-on.sh            # SMN 与 Edge 都开（演示完整链路）
#   NO_EDGE=1 sh deploy/notify-on.sh  # 只开 SMN，不启动 Edge
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml:docker-compose.ip.yml}"

echo "==> 开启 SMN 渠道（SMN_ENABLED=true）"
sed -i '/^SMN_ENABLED=/d' backend/.env.docker
printf 'SMN_ENABLED=true\n' >> backend/.env.docker
docker compose up -d --force-recreate --no-build falljepa >/dev/null 2>&1

if [ "${NO_EDGE:-0}" != "1" ]; then
    echo "==> 启动 Edge（模拟告警来源）"
    if docker ps -a --format '{{.Names}}' | grep -qx falljepa-edge; then
        docker start falljepa-edge >/dev/null 2>&1 || true
    else
        echo "WARN: 未找到 falljepa-edge 容器（Edge 未部署？）"
    fi
fi

sleep 8
docker compose ps
echo "--- health ---"
curl -k -s https://127.0.0.1:8443/health || true
echo
if [ "${NO_EDGE:-0}" = "1" ]; then
    echo "已开启邮件通知（SMN=true）；Edge 未启动。"
else
    echo "已开启邮件通知（SMN=true）；Edge 已启动。"
fi