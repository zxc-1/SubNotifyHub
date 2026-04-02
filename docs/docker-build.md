# Docker 构建指南

## 概述

本项目当前**默认提供单容器部署**，避免升级后自动多出一个 worker 容器：

- 默认 `docker-compose.yaml`：单容器，`APP_ROLE=all`，使用 `runtime-browser`
- 可选 `docker-compose.split.yaml`：双容器拆分（`api + worker`）
- `runtime-lite`：轻量镜像，不包含浏览器运行依赖
- `runtime-browser`：包含 CloakBrowser / UC 需要的 Chromium 运行依赖
- `runtime`：兼容别名，当前等价于 `runtime-browser`

请注意：

- **单容器默认方案不会减小浏览器依赖体积**，因为 browser 抓取仍然需要 Chromium 运行依赖
- 如果目标是减小主服务镜像，必须使用可选的拆分部署方案，而不是默认单容器方案

## 快速开始

### 默认：单容器 compose

```bash
docker compose up -d
```

默认会启动：

- `subnotifyhub`（单容器，`APP_ROLE=all`）

如启用 crawler，请同时配置：

- `CRAWLER_DB_PATH=/data/crawler/crawler.db`（SQLite 文件路径）

### 可选：拆分 api + worker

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

# 构建轻量镜像（仅适合 API / 不跑 browser 采集）
docker build --target runtime-lite -t subnotifyhub:lite .

# 构建带浏览器镜像（单容器默认 / worker 模式）
docker build --target runtime-browser -t subnotifyhub:browser .
```

## 运行容器

### 单容器默认模式

```bash
docker run -d -p 8000:8000   -e APP_ROLE=all   -v /path/to/media:/media   -v subnotifyhub_data:/data   --shm-size=1g   --name subnotifyhub   subnotifyhub:browser
```

### 可选拆分模式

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
- 适合 API-only 场景

### Runtime Browser

- 基于 `runtime-lite`
- 额外安装 Chromium 运行依赖和常用字体
- 适合单容器默认模式，或拆分部署中的 worker

## 默认与可选方案的区别

### 默认单容器

- 使用 `docker-compose.yaml`
- 只有一个 `subnotifyhub` 容器
- `APP_ROLE=all`
- 仍然包含浏览器依赖
- **优点**：部署方式与之前一致，不会自动多容器
- **缺点**：镜像体积不会明显下降

### 可选拆分部署

- 使用 `docker-compose.split.yaml`
- API 和 worker 分开
- API 可使用 `runtime-lite`
- **优点**：只有这个模式才能真正把主服务镜像减下来
- **缺点**：会多一个 worker 容器

## 健康检查

- 端点：`/health`
- 单容器 / API / worker 都可用
- worker 角色默认仅保留最小 `/health`

## 常见说明

### 1. 为什么默认还是单容器？

为了保持升级后的部署体验不变，避免默认 compose 自动新增 `subnotifyhub-worker`。

### 2. 为什么默认单容器还是很大？

因为 browser 抓取还在，Chromium 运行依赖仍然必须存在。想减体积只能走可选拆分部署。

### 3. 什么时候用 `runtime-lite`？

只有在明确不承担 browser 抓取的 API-only 场景下才建议使用。
