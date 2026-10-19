ARG PYTHON_VERSION=3.12
ARG NODE_VERSION=22
ARG PNPM_VERSION=11.2.2

# ============================================
# Stage 1: Frontend Builder - 构建管理台静态资源
# ============================================
FROM node:${NODE_VERSION}-slim AS frontend-builder

ARG PNPM_VERSION

WORKDIR /frontend

ENV PNPM_HOME=/pnpm
ENV PATH=$PNPM_HOME:$PATH

RUN corepack enable && corepack prepare pnpm@${PNPM_VERSION} --activate

COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml frontend/.npmrc ./
COPY frontend/patches/ ./patches/
RUN pnpm install --frozen-lockfile

COPY frontend/ ./
RUN pnpm build

# ============================================
# Stage 2: Builder - 安装依赖
# ============================================
FROM python:${PYTHON_VERSION}-slim AS builder

WORKDIR /build

# 安装 pip 依赖到独立目录
# - cache mount：下载的 wheel 跨构建复用，构建中断后可续传、加速重建
# - --retries/--timeout：抵御构建时上游 PyPI 的瞬时网络抖动（broken pipe / EOF）
COPY requirements/requirements.lock requirements.lock
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --retries 10 --timeout 120 --target=/build/deps -r requirements.lock

# ============================================
# Stage 3: Runtime Lite - 最小运行环境（不含浏览器）
# ============================================
FROM python:${PYTHON_VERSION}-slim AS runtime-lite

ARG APP_PORT=8000

# 创建非 root 用户
RUN groupadd --gid 1000 appgroup && \
    useradd --uid 1000 --gid appgroup --shell /bin/bash --create-home appuser

WORKDIR /app

# 仅安装基础运行依赖；不在 lite 镜像中安装浏览器运行库或浏览器本体
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 创建默认数据目录并授予运行用户权限（避免首次启动因 /data 不可写而失败）
RUN mkdir -p /data /data/logs /data/poster_cache /data/deadletter /data/blob_store \
    && chown -R appuser:appgroup /data

# 从 builder 复制 Python 依赖（包含 console_scripts，例如 uvicorn）
COPY --from=builder /build/deps /opt/deps

# 让 --target 安装的依赖可被 Python/命令行找到
ENV PYTHONPATH=/opt/deps
ENV PATH=/opt/deps/bin:$PATH

# 复制应用代码（设置所有权）
COPY --chown=appuser:appgroup . .
COPY --from=frontend-builder --chown=appuser:appgroup /frontend/dist /app/frontend/dist

COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

# 暴露端口
EXPOSE ${APP_PORT}

# 健康检查：正式单容器交付固定以 /readyz 作为就绪判定入口
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -fsS http://localhost:${APP_PORT}/readyz || exit 1

# 入口：先修复 /data（卷挂载会覆盖镜像内权限），再降权启动
ENTRYPOINT ["/docker-entrypoint.sh"]

# ============================================
# Stage 4: Runtime Browser - 浏览器 worker 运行环境
# ============================================
FROM runtime-lite AS runtime-browser

# NOTE: 新网关已移除官方 Playwright stealth backend，这里只保留
# CloakBrowser / UC 运行时需要的 Chromium 依赖和常用字体。
RUN apt-get update && apt-get install -y --no-install-recommends \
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
    fonts-liberation \
    fonts-noto-color-emoji \
    fonts-unifont \
    && rm -rf /var/lib/apt/lists/*

# ============================================
# Stage 5: Runtime (兼容别名，默认仍提供全量镜像)
# ============================================
FROM runtime-browser AS runtime
