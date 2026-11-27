#!/bin/sh
# 生成自签 TLS 证书（写入 compose 的 letsencrypt 卷），支持 IP 与域名。
#
# 用法：
#   DOMAIN=<server-host> sh deploy/init-selfsigned-cert.sh
#   DOMAIN=example.com  sh deploy/init-selfsigned-cert.sh
#   FORCE=1 DOMAIN=<server-host> sh deploy/init-selfsigned-cert.sh   # 覆盖重建
#
# 环境变量：
#   DOMAIN              证书 CN / SAN，必填（可以填公网 IP）
#   COMPOSE_PROJECT_NAME / PROJECT   compose 项目名，决定卷名 <项目>_letsencrypt
#   DAYS                 有效期，默认 825（浏览器接受的上限附近）
#   FORCE                设为 1 时重新生成已存在的证书
#
# 为什么要带 SAN：Chrome/Edge 对仅有 CN、没有 subjectAltName 的证书直接拒绝，
# 无法通过"继续访问"绕过；所以 IP 必须写进 IP: 类型的 SAN。
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PROJECT="${COMPOSE_PROJECT_NAME:-${PROJECT:-$(basename "$ROOT")}}"
DOMAIN="${DOMAIN:-}"
DAYS="${DAYS:-825}"
FORCE="${FORCE:-0}"

if [ -z "$DOMAIN" ]; then
    echo "缺少 DOMAIN：DOMAIN=<server-host> sh deploy/init-selfsigned-cert.sh" >&2
    exit 1
fi

# IPv6 含冒号；纯数字与点视为 IPv4；其余按域名处理
case "$DOMAIN" in
    *:*)        SAN="IP:${DOMAIN}" ;;
    *[!0-9.]*)  SAN="DNS:${DOMAIN}" ;;
    *)          SAN="IP:${DOMAIN}" ;;
esac
# 附带本机回环，便于宿主直接 curl -k https://localhost
SAN="${SAN},DNS:localhost,IP:127.0.0.1"

echo "生成自签证书：DOMAIN=$DOMAIN PROJECT=$PROJECT DAYS=$DAYS SAN=$SAN"

docker volume create "${PROJECT}_letsencrypt" >/dev/null

docker run --rm \
    -e DOMAIN -e SAN -e DAYS -e FORCE \
    -v "${PROJECT}_letsencrypt:/etc/letsencrypt" \
    --entrypoint /bin/sh certbot/certbot -c '
set -e
command -v openssl >/dev/null 2>&1 || apk add --no-cache openssl >/dev/null
DIR="/etc/letsencrypt/live/$DOMAIN"
mkdir -p "$DIR"
if [ -s "$DIR/fullchain.pem" ] && [ "$FORCE" != "1" ]; then
    echo "已存在证书：$DIR（需要重建时设 FORCE=1）"
else
    openssl req -x509 -nodes -newkey rsa:2048 -days "$DAYS" \
        -keyout "$DIR/privkey.pem" \
        -out "$DIR/fullchain.pem" \
        -subj "/CN=$DOMAIN" \
        -addext "subjectAltName=$SAN" \
        -addext "basicConstraints=critical,CA:TRUE" \
        -addext "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign" \
        -addext "extendedKeyUsage=serverAuth"
    echo "已生成：$DIR"
fi
openssl x509 -in "$DIR/fullchain.pem" -noout -subject -dates -ext subjectAltName
'

echo
echo "完成。浏览器首次访问会提示证书不受信任，这是自签证书的预期行为。"
echo "需要消除告警时，导出证书并安装到客户端受信任根证书列表："
echo "  docker run --rm --entrypoint cat -v ${PROJECT}_letsencrypt:/etc/letsencrypt \\"
echo "    certbot/certbot /etc/letsencrypt/live/${DOMAIN}/fullchain.pem > falljepa-selfsigned.crt"