#!/bin/sh
set -e
cd /app/backend
if [ ! -f "$IW_DB_PATH" ]; then
  echo "[entrypoint] 首次启动：导入 Phase 1 信源库..."
  python -X utf8 -m app.internal.import_sources || echo "[entrypoint] 导入失败，继续启动（可稍后手动导入）"
fi
echo "[entrypoint] 启动 API：0.0.0.0:$IW_PORT"
exec python -X utf8 -m uvicorn app.main:app --host 0.0.0.0 --port "$IW_PORT"
