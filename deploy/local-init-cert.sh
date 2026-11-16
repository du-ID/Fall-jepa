#!/bin/sh
# 本机联调：为本地 compose 项目生成本机自签证书（默认 30 天，CN/SAN=localhost）。
# 用法：DOMAIN=localhost sh deploy/local-init-cert.sh
#
# 实际实现收敛到 deploy/init-selfsigned-cert.sh，这里只提供本机默认值，
# 避免两份 openssl 逻辑各写一遍。需要 IP + SAN 的云端场景直接调用通用脚本。
set -e

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

DOMAIN="${DOMAIN:-localhost}" \
PROJECT="${PROJECT:-${COMPOSE_PROJECT_NAME:-falljepa-local}}" \
DAYS="${DAYS:-30}" \
    sh "$SCRIPT_DIR/init-selfsigned-cert.sh"