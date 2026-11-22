# 立即运行碰上「定时 run 只在等重试」：把重试提前，不另起 run

## 背景

#312 让「立即运行」在该计划的定时 run（cron / startup）还在跑时不再另起一个 run，返回 `PLAN_RUN_BUSY`。
「还在跑」包括有排队作业的 run。可排队作业里有一种并没有在抓：抓失败、正在退避等重试的作业
（`attempt > 0`，`run_after` 在将来）。这时点立即运行，提示「定时抓取还在进行」，实际什么都没在抓，
用户只能干等。

退避时长按 `next_backoff_sec(attempt) = min(3600, 10·2^attempt)`，作业默认 `max_attempt = 8`，
所以单次最长等 640 秒（第 7 次失败后），一个作业从第一次失败到判死前后约 21 分钟。
（#312 的 PR 说明写的「最长 1 小时」按的是退避上限，默认 `max_attempt` 下到不了。）

## 方案比较

| 方案 | 做法 | 问题 |
| --- | --- | --- |
| A 只改提示 | 拒绝时说「N 个页面在等重试，约 X 秒后」 | 用户点了「立即」，还是得干等 |
| B 等重试的 run 不算还在跑 | 放行，另起手动 run | 又回到两个 run 同抓一批版块、读写同一个 stop_tid 游标（#312 修的就是这个） |
| C 把等重试的作业提前 | 不另起 run，把定时 run 里等重试的作业 `run_after` 提前，worker 马上领走 | 退避被跳过，要防止撞上熔断白烧重试次数 |

选 C：满足「立即抓」，又不重叠。

## 规则（C）

只在这些条件同时满足时提前（`crawler/runs/store.py::expedite_retry_waits`）：

1. 本进程 worker 在跑（`_queue_workers_active`）。worker 不在时 `find_live_scheduled_run` 本来就不把排队作业算作还在跑。
2. 那个定时 run 没有进行中的作业，也没有已经能领的排队作业（`run_after <= now`）：有的话它确实在抓，照旧拒绝、不动退避。
3. 只动 `status = 'pending' AND attempt > 0 AND run_after > now` 的作业。

提前到 `max(now, 最近一次失败 + 熔断冷却)`，且不晚于原来的 `run_after`：

- 网关的熔断（`web_access/health.py`）在连续失败后冷却 120–180 秒（`web_access/profiles.yaml` 里各 profile 的
  `circuit_breaker_cooldown_sec`），冷却期内请求直接按 `circuit_open` 失败、照样算一次重试。刚失败就提前，
  等于白烧一次重试。冷却下限取这些值里最大的（`RETRY_COOLDOWN_FLOOR_S = 180`），有测试守着别和配置漂开。
- 「最近一次失败」取这个 run 里 `attempt > 0` 的作业里最新的 `updated_at`：同一个 run 的作业抓的是同一个站。
  提前不改 `updated_at`（只在 `meta.expedited_at` 记一笔），所以连点几次立即运行也不会把下限往后推。
- 不改 `attempt`，重试次数上限照旧，连点不会多抓。

结果仍是 `PLAN_RUN_BUSY`（没有另起 run），`details` 多带 `retry_jobs`（在等重试的作业数）、
`expedited_jobs`（这次提前了几个）、`retry_in_s`（最早的重试还要等几秒）。网页和 TG 据此说
「N 个抓失败的页面马上 / 约 X 后重试」，而不是「定时抓取还在进行」。

## 不做

- 不另起 run、不改 worker 领作业的逻辑、不改手动 run 自己的等重试（`_wait_for_delayed_run_job`）。
- 不按作业逐个查网关熔断状态（熔断状态在内存里按 host/mode/backend 记，作业到 host 的映射要解析参数，收益不值）。
