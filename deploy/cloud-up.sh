#!/bin/sh
# 演示/云端验证前一键启动应用，并做健康检查。
#
# 前置：已先在华为云控制台启动 RDS 与 DCS，且状态为「运行中」。
#       顺序不能反：后端启动会连 RDS 跑迁移，库没起来会失败并重启循环。
#
# 用法（服务器 /opt/falljepa 下）：
#   sh deploy/cloud-up.sh
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml:docker-compose.ip.yml}"

cat <<'EOF'
==> 启动前请确认（控制台）
  [ ] RDS for PostgreSQL 状态：运行中
  [ ] DCS for Redis      状态：运行中
未启动请先启动，否则后端迁移会失败并反复重启。
EOF

echo
echo "==> 启动应用容器"
docker compose up -d --no-build falljepa nginx
# Edge 是独立 docker run 的容器，不在 compose 内，需单独 start
if docker ps -a --format '{{.Names}}' | grep -qx falljepa-edge; then
    docker start falljepa-edge >/dev/null 2>&1 || true
    echo "已启动 falljepa-edge"
fi

echo
echo "==> 等待 /health 就绪（最多 60 秒）"
code=""
i=0
while [ "$i" -lt 30 ]; do
    code=$(curl -k -s -o /dev/null -w '%{http_code}' https://127.0.0.1:8443/health 2>/dev/null || true)
    if [ "$code" = "200" ]; then
        echo "health = 200，服务已就绪"
        break
    fi
    i=$((i + 1))
    sleep 2
done

if [ "$code" != "200" ]; then
    echo "WARN: /health 未在 60 秒内返回 200"
    echo "      排查：docker compose logs --tail=40 falljepa"
    echo "      确认 RDS/DCS 已「运行中」，且安全组/白名单放行"
    exit 1
fi

echo
echo "==> 容器状态"
docker compose ps
echo
echo "==> 建议再跑一次连通性验收："
echo "  docker compose run --rm --no-deps \\"
echo "    -v $ROOT/deploy/verify-cloud-services.py:/app/verify-cloud-services.py:ro \\"
echo "    falljepa python /app/verify-cloud-services.py"