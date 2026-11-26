#!/bin/sh
# 演示间隙省钱：停止应用容器，并提示在控制台停止按需实例 RDS / DCS。
#
# 用法（服务器 /opt/falljepa 下）：
#   sh deploy/cloud-down.sh
#
# 说明：只停应用容器，不备份数据、不删除卷；数据都在 RDS/DCS/OBS 里。
#       停止云实例需在控制台操作（各版本 CLI 停止接口不统一，控制台最稳）。
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml:docker-compose.ip.yml}"

echo "==> 停止应用容器：falljepa / falljepa-edge / nginx"
docker compose stop falljepa nginx 2>/dev/null || true
docker stop falljepa-edge >/dev/null 2>&1 || true

echo
echo "==> 当前容器状态"
docker ps -a --filter name=falljepa --format '{{.Names}} | {{.Status}}'

cat <<'EOF'

下一步（请在华为云控制台操作，脚本无法代做）：
  1) RDS for PostgreSQL：实例详情 -> 更多 -> 停止实例
  2) DCS for Redis     ：实例详情 -> 更多 -> 停止（若该规格支持停止）

费用说明：
  - 停止后仅收「存储 + 备份」费用，计算资源（vCPU/内存）不计费；
  - 停止 != 免费，确定长期不用请改为「释放」（释放前先 pg_dump 备份）。

提示：纯本地改代码请用 SQLite（backend/.env.local），无需启动任何云实例，
      也不要执行本脚本以外的操作；只有云端联调/演示才需要云实例。
EOF