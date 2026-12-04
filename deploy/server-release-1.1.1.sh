#!/bin/sh
# 服务器侧一键发布脚本（在 /opt/falljepa 目录执行）。
# 用法：sh deploy/server-release-1.1.1.sh 1.1.1
# 作用：备份 .env -> 指定镜像 tag -> docker compose build -> 重建容器 -> 健康检查 -> 打印迁移版本与日志。
# 前置：本次后端改动文件已由本机脚本上传到 backend/ 对应位置。
set -e

TAG="${1:-1.1.1}"
cd /opt/falljepa

echo "==> 备份 .env"
cp .env ".env.bak-$(date +%Y%m%d%H%M%S)"

echo "==> 设置镜像 tag：falljepa-cloud:${TAG}"
if grep -q '^FALLJEPA_IMAGE=' .env; then
    sed -i "s|^FALLJEPA_IMAGE=.*|FALLJEPA_IMAGE=falljepa-cloud:${TAG}|" .env
else
    printf '\nFALLJEPA_IMAGE=falljepa-cloud:%s\n' "${TAG}" >> .env
fi
grep '^FALLJEPA_IMAGE=' .env

echo "==> 构建镜像（1-5 分钟，requirements 未变会命中缓存）"
docker compose build

echo "==> 重建容器（启动时自动 alembic upgrade head）"
docker compose -f docker-compose.yml -f docker-compose.ip.yml up -d --no-build falljepa nginx

echo "==> 等待 /health（最多 120s）"
code=""
i=0
while [ "$i" -lt 60 ]; do
    code=$(curl -k -s -o /dev/null -w '%{http_code}' https://127.0.0.1:8443/health 2>/dev/null || true)
    [ "$code" = "200" ] && break
    i=$((i + 1))
    sleep 2
done
echo "==> health = ${code}"

echo "==> 容器状态"
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}' | grep falljepa || true

echo "==> alembic_version"
docker exec falljepa-cloud python -c "import sqlalchemy as sa; from app.config import settings; print(sa.create_engine(settings.database_url).connect().execute(sa.text('select version_num from alembic_version')).scalar())"

echo "==> 最近日志"
docker logs --tail=30 falljepa-cloud || true

if [ "$code" != "200" ]; then
    echo "!! health 非 200，请检查日志。回滚：把 .env 的 FALLJEPA_IMAGE 改回 falljepa-cloud:1.1.0 再： docker compose -f docker-compose.yml -f docker-compose.ip.yml up -d --no-build falljepa nginx" >&2
    exit 1
fi
echo "RELEASE_OK tag=${TAG}"