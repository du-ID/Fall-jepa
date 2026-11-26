#!/bin/sh
# 关闭邮件通知：停 Edge（告警来源）+ SMN_ENABLED=false（彻底不发邮件）。
#
# 用法（服务器 /opt/falljepa 下）：
#   sh deploy/notify-off.sh              # Edge 与 SMN 都关（最安静）
#   KEEP_EDGE=1 sh deploy/notify-off.sh  # 只关 SMN，保留 Edge 继续产生数据
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml:docker-compose.ip.yml}"

if [ "${KEEP_EDGE:-0}" != "1" ]; then
    echo "==> 停止 Edge（告警来源）"
    docker stop falljepa-edge >/dev/null 2>&1 || true
fi

echo "==> 关闭 SMN 渠道（SMN_ENABLED=false）"
sed -i '/^SMN_ENABLED=/d' backend/.env.docker
printf 'SMN_ENABLED=false\n' >> backend/.env.docker
docker compose up -d --force-recreate --no-build falljepa >/dev/null 2>&1

sleep 8
docker compose ps
echo "--- health ---"
curl -k -s https://127.0.0.1:8443/health || true
echo
if [ "${KEEP_EDGE:-0}" = "1" ]; then
    echo "已关闭邮件通知（SMN=false）；Edge 保留运行。"
else
    echo "已关闭邮件通知（SMN=false）；Edge 已停止。"
fi