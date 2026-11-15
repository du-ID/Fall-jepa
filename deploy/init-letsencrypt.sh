#!/usr/bin/env bash
# 首次签发 TLS 证书。用法：
#   export DOMAIN=example.com
#   export LETSENCRYPT_EMAIL=you@example.com
#   bash deploy/init-letsencrypt.sh
# 调试时可加 STAGING=1 走 Let's Encrypt 测试环境，避免触发正式环境限流。
set -euo pipefail

cd "$(dirname "$0")/.."

# 优先从项目根 .env 读取 DOMAIN / LETSENCRYPT_EMAIL（compose 也用同一个 .env）
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
fi

: "${DOMAIN:?请在项目根 .env 或环境变量中设置 DOMAIN}"
: "${LETSENCRYPT_EMAIL:?请在项目根 .env 或环境变量中设置 LETSENCRYPT_EMAIL}"
STAGING="${STAGING:-0}"

if [ -f "deploy/letsencrypt-ready/${DOMAIN}.conf" ]; then
    echo "证书似乎已签发（找到 ${DOMAIN}.conf），如需强制重签请先删除对应 lineage。"
fi

echo "==> 1/4 生成临时自签证书（让 nginx 能先启动，证书缺失会导致 nginx 起不来）"
docker compose run --rm --entrypoint /bin/sh certbot -c "
set -e
command -v openssl >/dev/null 2>&1 || apk add --no-cache openssl >/dev/null
mkdir -p /etc/letsencrypt/live/${DOMAIN}
if [ ! -s /etc/letsencrypt/live/${DOMAIN}/fullchain.pem ]; then
  openssl req -x509 -nodes -newkey rsa:2048 -days 1 \
    -keyout /etc/letsencrypt/live/${DOMAIN}/privkey.pem \
    -out /etc/letsencrypt/live/${DOMAIN}/fullchain.pem \
    -subj '/CN=${DOMAIN}'
fi
"

echo "==> 2/4 构建并启动服务（nginx 读取临时证书）"
docker compose up -d --build
sleep 5

echo "==> 3/4 通过 HTTP-01 (webroot) 申请正式证书"
STAGING_ARG=""
if [ "${STAGING}" = "1" ]; then
    STAGING_ARG="--staging"
    echo "    使用 Let's Encrypt STAGING 环境"
fi
docker compose run --rm --entrypoint certbot certbot certonly \
    --webroot -w /var/www/certbot \
    -d "${DOMAIN}" \
    -m "${LETSENCRYPT_EMAIL}" \
    --agree-tos --no-eff-email --force-renewal \
    ${STAGING_ARG}

echo "==> 4/4 校验并重载 nginx"
docker compose exec nginx nginx -t
docker compose exec nginx nginx -s reload

echo "完成：https://${DOMAIN}/"
echo "续期由 certbot 容器每 12 小时自动执行，nginx 每 6 小时 reload 一次以加载新证书。"