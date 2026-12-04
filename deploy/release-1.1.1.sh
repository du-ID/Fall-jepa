#!/usr/bin/env bash
# 发布方式：本地生成自包含载荷脚本 -> scp 单文件 -> ssh -t 执行该文件。
# 说明：本机 Git-Bash 的 ssh 无 -t 时不会回显/执行远程命令，必须用 ssh -t。
# 用法（仓库根目录 git-bash）：
#   HOST=root@<server-host> bash deploy/release-1.1.1.sh
# 可选：TAG=1.1.1、REMOTE=/opt/falljepa
# 调试（不连服务器，仅生成载荷供校验）：DRY_RUN=1 HOST=x bash deploy/release-1.1.1.sh
set -euo pipefail

: "${HOST:?用法: HOST=root@<server-host> bash deploy/release-1.1.1.sh}"
REMOTE="${REMOTE:-/opt/falljepa}"
TAG="${TAG:-1.1.1}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PAYLOAD="$ROOT/deploy/_payload.run.sh"
cd "$ROOT"

FILES=(
    backend/app/models.py
    backend/app/live_session.py
    backend/app/serializers.py
    backend/app/routers/live_sessions.py
    backend/migrations/versions/c4d5e6f7a8b9_add_live_session_camera.py
)

{
    printf 'set -e\n'
    printf 'cd %s\n' "$REMOTE"
    printf 'mkdir -p backend/app/routers backend/migrations/versions deploy\n'
    local_f=""
    for local_f in "${FILES[@]}"; do
        printf "base64 -d > '%s' <<'__FJ_EOF__'\n" "$local_f"
        base64 -w0 "$local_f"
        printf '\n'
        printf '__FJ_EOF__\n'
    done
    sed '1{/^#!/d;}' deploy/server-release-1.1.1.sh
} > "$PAYLOAD"

echo "==> 载荷已生成: $PAYLOAD ($(wc -c < "$PAYLOAD") bytes)"

if [ "${DRY_RUN:-0}" = "1" ]; then
    exit 0
fi

echo "==> 上传载荷到 $HOST:$REMOTE/deploy/"
scp "$PAYLOAD" "$HOST:$REMOTE/deploy/_payload.run.sh"

echo "==> 远程执行发布（tag=${TAG}）"
ssh -t "$HOST" "bash $REMOTE/deploy/_payload.run.sh $TAG"

rm -f "$PAYLOAD"