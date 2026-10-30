#!/bin/sh
set -e

APP_PORT="${APP_PORT:-8000}"
APP_ROLE="${APP_ROLE:-all}"
APP_MODULE="${APP_MODULE:-app:app}"

export APP_PORT
export APP_ROLE
export APP_MODULE

log_info() {
  echo "[entrypoint] $1" >&2
}

log_warn() {
  echo "[entrypoint][warn] $1" >&2
}

# Note: when /data is mounted as a Docker volume, it overrides the image
# directory and ownership. Fix permissions at container start.
if mkdir -p /data /data/logs /data/poster_cache /data/deadletter /data/blob_store; then
  log_info "✅ 已确认运行数据目录存在：/data 及其子目录可用于日志、海报缓存和死信存储。"
else
  log_warn "⚠️ 创建运行数据目录失败：容器后续可能无法写入日志、缓存或死信文件。请检查挂载卷权限后重试。"
fi

if chown -R appuser:appgroup /data; then
  log_info "✅ 已校正 /data 目录权限：运行用户 appuser 现在可以读写挂载卷。"
else
  log_warn "⚠️ 校正 /data 目录权限失败：如果后续出现无法写入 /data 的错误，请检查宿主机挂载卷属主/权限。"
fi

# If a previous run created /data/.env as root with 0600, appuser can't read it.
# Make sure appuser owns it (best-effort).
if [ -e /data/.env ]; then
  if chown appuser:appgroup /data/.env; then
    log_info "✅ 已校正 /data/.env 文件属主：运行用户现在可以读取运行时配置。"
  else
    log_warn "⚠️ 校正 /data/.env 文件属主失败：如果应用启动后读取不到配置，请检查该文件权限。"
  fi
  if chmod 600 /data/.env; then
    log_info "✅ 已收紧 /data/.env 文件权限：仅允许运行用户读取配置。"
  else
    log_warn "⚠️ 设置 /data/.env 文件权限失败：配置文件可能存在权限风险，请检查宿主机文件系统。"
  fi
fi

# 强制启用终端颜色支持
export TERM="${TERM:-xterm-256color}"
export FORCE_COLOR=1
export PYTHONUNBUFFERED=1

log_info "▶️ 容器启动准备完成：当前 APP_ROLE=${APP_ROLE}，APP_MODULE=${APP_MODULE}，APP_PORT=${APP_PORT}。"
case "${APP_ROLE}" in
  api)
    log_info "ℹ️ 当前角色为 API：建议使用 runtime-lite 镜像；将暴露完整管理后台和 API 路由。"
    ;;
  worker)
    log_info "ℹ️ 当前角色为 Worker：建议使用 runtime-browser 镜像；默认仅保留 /health 用于健康检查。"
    ;;
  all)
    log_info "ℹ️ 当前角色为 All：建议仅用于兼容场景；若需减小镜像和降低互相影响，建议拆分为 api + worker。"
    ;;
  *)
    log_warn "⚠️ APP_ROLE=${APP_ROLE} 不是受支持的角色值：应用将按自身配置继续启动。请检查环境变量是否拼写正确。"
    ;;
esac

# --no-proxy-headers：来源 IP 只按配置页的可信代理（WEBHOOK_TRUSTED_PROXY_IPS）解析，uvicorn 不再按 FORWARDED_ALLOW_IPS 另改一遍
exec su -s /bin/sh appuser -c 'exec python -m uvicorn "$APP_MODULE" --host 0.0.0.0 --port "$APP_PORT" --workers 1 --no-access-log --no-proxy-headers'
