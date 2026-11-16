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

echo "==> alembic upgrade (empty database)"
EMPTY_DB=".ci-migrate.db"
BASELINE_DB=".ci-migrate-baseline.db"
trap 'rm -f "$EMPTY_DB" "$EMPTY_DB-wal" "$EMPTY_DB-shm" "$BASELINE_DB" "$BASELINE_DB-wal" "$BASELINE_DB-shm"' EXIT
DATABASE_URL="sqlite:///./${EMPTY_DB}" "$PYTHON" -m alembic -c backend/alembic.ini upgrade head
DATABASE_URL="sqlite:///./${EMPTY_DB}" "$PYTHON" scripts/check_schema.py

echo "==> migration from baseline (initial -> head)"
# 模拟历史库：只到初始 schema，再由启动迁移补齐后续列
DATABASE_URL="sqlite:///./${BASELINE_DB}" "$PYTHON" -m alembic -c backend/alembic.ini upgrade 6999a811f2a3
PYTHONPATH=backend DATABASE_URL="sqlite:///./${BASELINE_DB}" "$PYTHON" -m app.migrate
DATABASE_URL="sqlite:///./${BASELINE_DB}" "$PYTHON" scripts/check_schema.py

echo "==> migration idempotency"
PYTHONPATH=backend DATABASE_URL="sqlite:///./${BASELINE_DB}" "$PYTHON" -m app.migrate

echo "CI OK"