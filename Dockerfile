# ============================================
# Stage 1: Builder - 安装依赖
# ============================================
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim AS builder

WORKDIR /build

# 安装 pip 依赖到独立目录
COPY requirements/requirements.txt requirements.txt
RUN pip install --no-cache-dir --target=/build/deps -r requirements.txt

# ============================================
# Stage 2: Runtime - 最小运行环境
# ============================================
FROM python:${PYTHON_VERSION}-slim AS runtime

ARG APP_PORT=8000

# 创建非 root 用户
RUN groupadd --gid 1000 appgroup && \
    useradd --uid 1000 --gid appgroup --shell /bin/bash --create-home appuser

WORKDIR /app

# 安装运行时系统依赖
# NOTE: 不使用 `playwright install --with-deps`，因为它在 Debian trixie 上会尝试安装
# `ttf-ubuntu-font-family` 等已被移除的包，导致构建失败。
# 这里显式安装 Chromium 运行所需依赖 + 常用字体，然后仅下载浏览器本体。
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    # Playwright/Chromium runtime deps
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libatspi2.0-0 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libcairo2 \
    libx11-6 \
    libxext6 \
    libxshmfence1 \
    # fonts
    fonts-liberation \
    fonts-noto-color-emoji \
    fonts-unifont \
    && rm -rf /var/lib/apt/lists/*

# 创建默认数据目录并授予运行用户权限（避免首次启动因 /data 不可写而失败）
RUN mkdir -p /data /data/logs /data/poster_cache /data/deadletter /data/blob_store \
    && chown -R appuser:appgroup /data

# 从 builder 复制 Python 依赖（包含 console_scripts，例如 uvicorn）
COPY --from=builder /build/deps /opt/deps

# 让 --target 安装的依赖可被 Python/命令行找到
ENV PYTHONPATH=/opt/deps
ENV PATH=/opt/deps/bin:$PATH

# Playwright (browser strong-mode)
# - Keep browsers in a shared, readable path
# - Install Chromium at build time (OS deps are installed above)
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN mkdir -p ${PLAYWRIGHT_BROWSERS_PATH} \
    && python -m playwright install chromium \
    && chown -R appuser:appgroup ${PLAYWRIGHT_BROWSERS_PATH} \
    && rm -rf /var/lib/apt/lists/*

# 复制应用代码（设置所有权）
COPY --chown=appuser:appgroup . .

COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

# 暴露端口
EXPOSE ${APP_PORT}

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:${APP_PORT}/health || exit 1

# 入口：先修复 /data（卷挂载会覆盖镜像内权限），再降权启动
ENTRYPOINT ["/docker-entrypoint.sh"]
