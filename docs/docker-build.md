# Docker 构建指南

## 概述

本项目当前**默认提供单容器部署**，避免升级后自动多出一个 worker 容器：

- 默认 `docker-compose.yaml`：单容器，`APP_ROLE=all`，使用 `runtime-browser`
- 历史样例 `docker-compose.split.yaml`：保留旧的双容器拆分示例（`api + worker`），**不属于当前正式交付目标**
- `runtime-lite`：轻量镜像，不包含浏览器运行依赖
- `runtime-browser`：包含 CloakBrowser / UC 需要的 Chromium 运行依赖
- `runtime`：兼容别名，当前等价于 `runtime-browser`

请注意：

- **单容器默认方案不会减小浏览器依赖体积**，因为 browser 抓取仍然需要 Chromium 运行依赖
- 当前正式交付路径只有单容器；若未来要重新启用拆分部署或围绕减体积做拓扑调整，必须先回到 runtime delivery spec review，而不是把历史样例直接当现行推荐方案

## 快速开始

### 默认：单容器 compose

```bash
docker compose up -d
```

默认会启动：

- `subnotifyhub`（单容器，`APP_ROLE=all`）

如启用 crawler，请同时配置：

- `CRAWLER_DB_PATH=/data/crawler/crawler.db`（SQLite 文件路径）

### 历史样例：拆分 api + worker

以下内容仅作为仓内保留的历史样例，便于排查旧环境或人工实验；它**不是**当前正式交付路径，也**不是**默认推荐方案。

```bash
docker compose -f docker-compose.split.yaml up -d
```

这个模式会启动：

- `subnotifyhub`（`APP_ROLE=api`，推荐 `runtime-lite`）
- `subnotifyhub-worker`（`APP_ROLE=worker`，推荐 `runtime-browser`）

## 构建镜像

```bash
# 兼容旧方式：默认构建全量镜像（等价于 runtime-browser）
docker build -t subnotifyhub:latest .

# 构建轻量镜像（仅适合非默认、非正式交付的 API-only 兼容/实验场景）
docker build --target runtime-lite -t subnotifyhub:lite .

# 构建带浏览器镜像（当前正式单容器默认）
docker build --target runtime-browser -t subnotifyhub:browser .
```

## 运行容器

### 单容器默认模式

```bash
docker run -d -p 8000:8000   -e APP_ROLE=all   -v /path/to/media:/media   -v subnotifyhub_data:/data   --shm-size=1g   --name subnotifyhub   subnotifyhub:browser
```

### 历史样例：拆分模式

```bash
# API
docker run -d -p 8000:8000   -e APP_ROLE=api   -v /path/to/media:/media   -v subnotifyhub_data:/data   --name subnotifyhub_api   subnotifyhub:lite

# Worker
docker run -d   -e APP_ROLE=worker   -v /path/to/media:/media   -v subnotifyhub_data:/data   --shm-size=1g   --name subnotifyhub_worker   subnotifyhub:browser
```

## 多阶段构建说明

### Runtime Lite

- 不安装 Chromium 运行库
- 不安装浏览器运行依赖
- 仅适合非默认、非正式交付的 API-only 兼容/实验场景

### Runtime Browser

- 基于 `runtime-lite`
- 额外安装 Chromium 运行依赖和常用字体
- 适合当前正式单容器默认模式

## 默认单容器与历史样例的区别

### 默认单容器

- 使用 `docker-compose.yaml`
- 只有一个 `subnotifyhub` 容器
- `APP_ROLE=all`
- 仍然包含浏览器依赖
- **优点**：部署方式与之前一致，不会自动多容器
- **缺点**：镜像体积不会明显下降

### 历史拆分样例

- 使用 `docker-compose.split.yaml`
- API 和 worker 分开
- API 可使用 `runtime-lite`
- **定位**：仅保留为历史样例或人工实验，不属于当前正式交付目标
- **限制**：不能拿它冒充默认方案、正式 release gate 或当前推荐部署路径

## 健康检查

- 正式 probe 列表：`/livez`、`/readyz`、`/startupz`、`/health`
- `docker-compose.yaml` 的 healthcheck 固定打 `http://localhost:8000/readyz`
- 镜像内 `HEALTHCHECK` 固定打 `http://localhost:${APP_PORT}/readyz`
- `/health` 继续保留为兼容聚合视图，但正式就绪判定以 `/readyz` 为准

### APP_ROLE probe 矩阵

| 场景 | APP_ROLE | Compose | Healthcheck | 说明 |
| --- | --- | --- | --- | --- |
| 正式单容器 | `all` | `docker-compose.yaml` | `/readyz` | 当前唯一正式交付姿势，就绪判定使用正式 readiness probe。 |
| 历史拆分 API | `api` | `docker-compose.split.yaml` | `/health` | 拆分样例保留 `/health` 兼容聚合视图，用于旧环境排查，不代表正式就绪口径。 |
| 历史拆分 Worker | `worker` | `docker-compose.split.yaml` | `/health` | worker 最小健康检查仅证明进程与兼容视图可达；正式 runtime baseline 不使用此样例。 |

## Runtime Baseline

正式单容器运行留证统一使用 runtime baseline，而不是复用 Day 1 功能基线。

本地执行命令：

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py
```

如需手工指定产物路径，命名必须保持单容器正式格式：

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py \
  --report-file data/baseline/runtime-single-container-all-<timestamp>.json
```

runtime baseline 产物至少包含以下顶层字段：

- `compose_config`
- `executed_commands`
- `summary`

nightly regression 会在测试后执行 `scripts/runtime_baseline.py`，把最新的
`data/baseline/runtime-single-container-all-*.json` 校验后复制为
`artifacts/runtime-baseline-single-container-all.json`，再以
`runtime-baseline-single-container-all` artifact 名称上传。

## 常见说明

### 1. 为什么默认还是单容器？

为了保持升级后的部署体验不变，避免默认 compose 自动新增 `subnotifyhub-worker`。

### 2. 为什么默认单容器还是很大？

因为 browser 抓取还在，Chromium 运行依赖仍然必须存在。当前正式交付先优先保证单容器一致性；如果未来要为了减体积重新讨论拆分拓扑，需要先更新 runtime delivery spec，而不是直接把历史样例升格成推荐路径。

### 3. 什么时候用 `runtime-lite`？

只有在明确不承担 browser 抓取的非默认、非正式交付 API-only 兼容/实验场景下才建议使用。
