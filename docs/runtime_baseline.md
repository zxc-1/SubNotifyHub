# Runtime Baseline（single-container + all）

## 目标

- 这份基线只服务当前正式交付姿势：`single-container + APP_ROLE=all`。
- 它负责把运行交付层的关键事实留证下来：`docker compose config`、正式 probes、`/metrics`、容器 restart recovery。
- baseline 产物命名固定为 `data/baseline/runtime-single-container-all-<timestamp>.json`，避免和功能基线、历史 split 样例混在一起。

## 执行命令

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py
```

如需手动指定输出文件：

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py \
  --report-file data/baseline/runtime-single-container-all-20260412T041838Z.json
```

## 脚本做的事情

`scripts/runtime_baseline.py` 会按下面的顺序执行：

1. 读取仓内 `docker-compose.yaml`，生成一份临时 runtime compose 文件，保持 `single-container + all`，同时把基线环境收敛到 repo-local 最小姿势。
2. 先跑 `docker compose config`，把 compose 可解析性和关键摘要写入报告。
3. 执行 `docker compose up -d --build`。
4. 轮询 `/startupz`、`/readyz`、`/livez`、`/health`，并单独抓取 `/metrics`。
5. 执行一次 `docker compose restart subnotifyhub`，再次轮询 probes，确认 restart recovery。
6. 无论成功失败，都会在 `finally` 里执行 `docker compose down -v`，避免把脏容器、脏卷留在本地。

## 基线环境约束

- 姿势固定：`single-container + all`
- 对外依赖替代：
  - `NOTIFIER_DRY_RUN=1`
  - `FORWARD_BRIDGE_ENABLED=0`
  - `CRAWLER_ENABLED=0`
- 脚本会把 `/media` 映射改成 repo-local 目录，避免依赖宿主机历史路径。
- `/metrics` 会记录 `metrics_reachable`，但它不是 readiness 的硬依赖；若失败，应排查但不要把它和 `/readyz` 混成同一条门禁。

## 通过标准

- `docker compose config` 成功。
- 首轮 probes 达标：
  - `/startupz` 返回 `status=ok`
  - `/readyz` 与 `/health` 返回 `status in {ok, degraded}`
  - `/livez` 返回 `status=ok`
- `docker compose restart subnotifyhub` 之后，第二轮 probes 再次达标。
- 报告 JSON 至少包含这些字段：
  - `generated_at_utc`
  - `executed_commands`
  - `posture`
  - `role`
  - `compose_config`
  - `probe_results`
  - `metrics_reachable`
  - `restart_recovery`
  - `summary`
  - `coverage`

## 失败处理

- 如果 `docker compose` 不可用、`config` 失败、`up` 失败、probes 不收敛，脚本必须非零退出，并在报告里写清 `failure.stage` 和失败原因。
- baseline 报告不能把“服务没跑起来”伪装成通过；失败时也要留下可追溯的命令记录和阶段信息。

## 与 Day 1 的边界

- `docs/day1_baseline.md` + `scripts/day1_baseline.py` 是通知主链的功能基线。
- `docs/runtime_baseline.md` + `scripts/runtime_baseline.py` 才是当前正式单容器交付姿势的 runtime baseline。
- 两份基线要并存，但命名、职责和口径必须分开，别一锅炖了。
