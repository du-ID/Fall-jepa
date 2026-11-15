#!/bin/sh
# 本机联调：为本地 compose 项目生成本机自签证书（有效期 30 天）
# 用法：DOMAIN=localhost sh deploy/local-init-cert.sh
set -e

PROJECT="${PROJECT:-falljepa-local}"
DOMAIN="${DOMAIN:-localhost}"

docker volume create "${PROJECT}_letsencrypt" >/dev/null

docker run --rm --entrypoint /bin/sh -v "${PROJECT}_letsencrypt:/etc/letsencrypt" certbot/certbot -c "
set -e
command -v openssl >/dev/null 2>&1 || apk add --no-cache openssl >/dev/null
mkdir -p /etc/letsencrypt/live/${DOMAIN}
if [ ! -s /etc/letsencrypt/live/${DOMAIN}/fullchain.pem ]; then
  openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
    -keyout /etc/letsencrypt/live/${DOMAIN}/privkey.pem \
    -out /etc/letsencrypt/live/${DOMAIN}/fullchain.pem \
    -subj /CN=${DOMAIN}
fi
ls -l /etc/letsencrypt/live/${DOMAIN}
"