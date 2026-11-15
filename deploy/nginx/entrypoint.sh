#!/bin/sh
# 自定义 nginx 启动脚本：
# 1) 用 envsubst 生成模板配置（官方 entrypoint 只在 command 是 nginx 时才做，会与定时 reload 冲突）
# 2) 后台每 6 小时 reload，加载 certbot 续期后的新证书
# 3) 前台运行 nginx
set -e

DOMAIN_VALUE="${DOMAIN:-localhost}"
EDGE_UPSTREAM_VALUE="${EDGE_UPSTREAM:-host.docker.internal:9100}"

if [ -d /etc/nginx/templates ]; then
    for template in /etc/nginx/templates/*.template; do
        [ -f "$template" ] || continue
        output="/etc/nginx/conf.d/$(basename "$template" .template)"
        awk -v d="$DOMAIN_VALUE" -v e="$EDGE_UPSTREAM_VALUE" \
            '{ gsub(/\$\{DOMAIN\}/, d); gsub(/\$\{EDGE_UPSTREAM\}/, e); print }' \
            "$template" > "$output"
        echo "generated $output (domain=$DOMAIN_VALUE, edge=$EDGE_UPSTREAM_VALUE)"
    done
fi

(while :; do sleep 6h; nginx -s reload; done) &

exec nginx -g 'daemon off;'