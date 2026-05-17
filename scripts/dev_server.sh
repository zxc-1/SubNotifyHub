#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PY="./.venv/bin/python3.12"
if [[ "${1:-}" == "--print-env" ]]; then
  if [[ ! -x "$PY" ]]; then
    PY="$(command -v python3 || command -v python || true)"
  fi
else
  bash scripts/ensure_worktree_venv.sh >/dev/null
fi

if [[ -z "${PY:-}" || ! -x "$PY" ]]; then
  echo "未找到可用 Python：$PY" >&2
  exit 1
fi

DEBUG_ROOT_ABS="${DEBUG_ROOT:-$ROOT_DIR/var/debug}"
case "$DEBUG_ROOT_ABS" in
  /*) ;;
  *) DEBUG_ROOT_ABS="$ROOT_DIR/$DEBUG_ROOT_ABS" ;;
esac
DEBUG_ROOT_ABS="$("$PY" - <<'PY' "$DEBUG_ROOT_ABS"
from pathlib import Path
import sys
print(Path(sys.argv[1]).expanduser().resolve())
PY
)"

RUN_DIR="${SUBNOTIFY_DEBUG_RUN_DIR:-$DEBUG_ROOT_ABS/local-run}"
case "$RUN_DIR" in
  /*) ;;
  *) RUN_DIR="$ROOT_DIR/$RUN_DIR" ;;
esac
RUN_DIR="$("$PY" - <<'PY' "$RUN_DIR"
from pathlib import Path
import sys
print(Path(sys.argv[1]).expanduser().resolve())
PY
)"

# 本地调试入口强制覆盖所有可写运行态路径，避免继承 shell 里的正式 data/ 路径。
export DEBUG_ROOT="$DEBUG_ROOT_ABS"
export SUBNOTIFY_DEBUG_RUN_DIR="$RUN_DIR"
export DATA_FALLBACK_ROOT="$RUN_DIR/fallback"

export APP_ROLE="${APP_ROLE:-all}"
export NOTIFIER_DRY_RUN="1"

export CRAWLER_DB_PATH="$RUN_DIR/crawler/crawler.db"
export CRAWLER_PUBLIC_DB_PATH="$RUN_DIR/crawler/public.db"
export CRAWLER_COVER_DIR="$RUN_DIR/crawler/covers"
export CRAWLER_BROWSER_STATE_DIR="$RUN_DIR/crawler/browser_state"
export COVER_CACHE_DIR="$RUN_DIR/crawler/cover_cache"

export TG_BOT_DB_PATH="$RUN_DIR/tg_bot/tg_bot.db"
export TG_BOT_POLL_OFFSET_PATH="$RUN_DIR/tg_bot/tg_bot_offset.json"
export WEBHOOK_OUTBOX_DB_PATH="$RUN_DIR/tg_bot/webhook_outbox.db"

export ADMIN_PASSWORD_FILE="$RUN_DIR/admin/emby_notifier_admin.json"
export ADMIN_SESSION_SECRET_PATH="$RUN_DIR/admin/.admin_session_secret"
export ADMIN_INIT_PASSWORD_PATH="$RUN_DIR/admin/.admin_init_password"
export ENV_PATH="$RUN_DIR/admin/.env"
export UI_PREFS_PATH="$RUN_DIR/admin/ui_prefs.json"

export RECENT_STORE_PATH="$RUN_DIR/notifier/recent_entries.json"
export POSTER_CACHE_DIR="$RUN_DIR/notifier/poster_cache"
export NOTIFIER_DEADLETTER_DIR="$RUN_DIR/notifier/deadletter"

export DEDUP_DATA_DIR="$RUN_DIR/dedup"

mkdir -p \
  "$DATA_FALLBACK_ROOT" \
  "$(dirname -- "$CRAWLER_DB_PATH")" \
  "$(dirname -- "$CRAWLER_PUBLIC_DB_PATH")" \
  "$CRAWLER_COVER_DIR" \
  "$CRAWLER_BROWSER_STATE_DIR" \
  "$COVER_CACHE_DIR" \
  "$(dirname -- "$TG_BOT_DB_PATH")" \
  "$(dirname -- "$WEBHOOK_OUTBOX_DB_PATH")" \
  "$(dirname -- "$ADMIN_PASSWORD_FILE")" \
  "$(dirname -- "$ENV_PATH")" \
  "$(dirname -- "$RECENT_STORE_PATH")" \
  "$POSTER_CACHE_DIR" \
  "$NOTIFIER_DEADLETTER_DIR" \
  "$DEDUP_DATA_DIR"

if [[ "${1:-}" == "--print-env" ]]; then
  for key in \
    DEBUG_ROOT SUBNOTIFY_DEBUG_RUN_DIR DATA_FALLBACK_ROOT \
    CRAWLER_DB_PATH CRAWLER_PUBLIC_DB_PATH CRAWLER_COVER_DIR CRAWLER_BROWSER_STATE_DIR COVER_CACHE_DIR \
    TG_BOT_DB_PATH TG_BOT_POLL_OFFSET_PATH WEBHOOK_OUTBOX_DB_PATH \
    ADMIN_PASSWORD_FILE ADMIN_SESSION_SECRET_PATH ADMIN_INIT_PASSWORD_PATH ENV_PATH UI_PREFS_PATH \
    RECENT_STORE_PATH POSTER_CACHE_DIR NOTIFIER_DEADLETTER_DIR DEDUP_DATA_DIR \
    APP_ROLE NOTIFIER_DRY_RUN; do
    printf '%s=%s\n' "$key" "${!key}"
  done
  exit 0
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-18001}"

exec "$PY" -m uvicorn app:app --host "$HOST" --port "$PORT" "$@"
