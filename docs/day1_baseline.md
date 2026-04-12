# Day 1 功能基线（2026-03-20）

## 定位说明

- 这份文档记录的是通知主链的“功能基线”，方便后续 Day 2 ~ Day 10 迭代做相对对比。
- 它**不是 runtime baseline**；完整的单容器运行交付基线请看 `docs/runtime_baseline.md`。
- Day 1 关注的是“Webhook 回放 + 重启演练 + 通知链路指标”，不是 `docker compose`、formal probes、`/metrics` 与 restart recovery 的完整运行交付留证。

## 目标

- 固化通知主链当前“未优化前”基线，后续 Day 2~Day 10 改动都按同一口径复跑对比。
- 覆盖 3 个核心维度：测试通过率、Webhook 回放稳定性、重启恢复能力。

## 执行命令

```bash
/usr/bin/time -p .venv/bin/python3.12 -m pytest \
  tests/unit/test_worker_enqueue_result.py \
  tests/unit/test_worker_health_route_pr5.py \
  tests/unit/test_metrics.py \
  tests/integration/test_integration_webhook_e2e.py
```

```bash
/usr/bin/time -p .venv/bin/python3.12 scripts/day1_baseline.py
```

## 基线结果

### 1) 测试基线（通知主链相关）

- 用例数：`7`
- 结果：`7 passed`
- pytest 耗时：`1.96s`
- 命令总耗时（real）：`2.53s`

### 2) 回放 + 重启演练基线

- 回放参数：
  - `events=100`
  - `duplicates=20`
  - `post_restart_duplicates=20`
  - `duplicate_source_mod=10`
- 汇总结果：
  - 总请求：`140`
  - Ingress OK（`ACCEPTED + DUPLICATE`）：`140`
  - `ACCEPTED`：`110`
  - `DUPLICATE`：`30`
  - 失败/队列满：`0`
  - `ingress_success_rate`：`1.0`
  - `duplicate_rate`：`0.214286`
  - `post_restart_duplicate_drop_rate`：`0.5`
  - 重启恢复时间：`133.67 ms`

### 3) 指标快照（核心）

- `enqueue_success=110`
- `enqueue_full=0`
- `enqueue_dropped=0`
- `notify_success=110`
- `notify_retry_scheduled=0`
- `notify_failed_permanent=0`
- `notify_deadletter_written=0`

## 产物文件

- 回放报告 JSON：`data/baseline/day1-baseline-20260320T115300Z.json`
- 基线脚本：`scripts/day1_baseline.py`

## 口径说明（避免误读）

- 回放脚本默认使用 `NOTIFIER_DRY_RUN=1`，并注入 `FakeNotifier`，避免外部 Telegram 依赖影响基线稳定性。
- 脚本默认设置 `CRAWLER_ENABLED=0`、`FORWARD_BRIDGE_ENABLED=0`，只测通知主链，不把爬虫/转发桥噪声算进去。
- 该基线用于“相对对比”，不是线上真实峰值压测结果。
- 该基线是功能基线，不覆盖 `single-container + all` 的完整 runtime delivery 合同；运行交付基线请转到 `docs/runtime_baseline.md`。

## Day 2 准入门槛

- 新改动合入前，至少保证：
  - 上述 7 个测试继续全绿。
  - `scripts/day1_baseline.py` 复跑后 `failed_or_queue_full = 0`。
  - `ingress_success_rate` 不低于当前基线（`1.0`）。
