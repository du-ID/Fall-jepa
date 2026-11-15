#!/usr/bin/env bash
# 本地与 CI 共用：编译、契约产物、pytest、Alembic 迁移
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python}"

echo "==> compileall"
"$PYTHON" -m compileall -q backend/app common/sdk/python/falljepa_contracts

echo "==> contract artifacts"
"$PYTHON" common/sdk/python/generate.py
git diff --exit-code -- common/sdk/python/falljepa_contracts

echo "==> pytest"
( cd backend && "$PYTHON" -m pytest -q )

echo "==> alembic upgrade"
TMP_DB=".ci-migrate.db"
trap 'rm -f "$TMP_DB" "$TMP_DB-wal" "$TMP_DB-shm"' EXIT
DATABASE_URL="sqlite:///./${TMP_DB}" "$PYTHON" -m alembic -c backend/alembic.ini upgrade head

echo "CI OK"