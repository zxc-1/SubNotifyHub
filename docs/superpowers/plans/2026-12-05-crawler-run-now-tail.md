# 立即运行留在后台的那一段：网页提示和再点一次（2026-12-05）

接 `2026-12-05-crawler-run-once-real-result.md`（#339）。采集服务开着时，立即运行跑完自己那段就返回，
剩下的作业还在后台 worker 手里。#339 让 TG 消息和「采集完成」通知等这一轮跑完再出，还剩两处：

## 问题

- 网页「立即运行」：接口返回后提示「完成，抓到 N 条」。N 是任务卡上最近一轮到这时的入库数，这一轮其实还在后台抓。
  采集服务没开时（剩下的作业没人领）也是这句。
- 再点一次：建手动 run 前只查「还在跑的定时 run」，上一次立即运行不算（`find_live_scheduled_run` 的说明是
  「同一进程里的手动运行本来就逐个跑」，但排队锁在立即执行那段跑完就放开了）。网页的运行按钮只在请求路上禁用，
  接口一返回就能再点：另起一轮，和后台还在跑的那一轮一起抓同一批版块。TG 和网页之间也挡不住。

## 改法

1. `crawler/runs/store.py`：`find_live_scheduled_run` 改名 `find_live_run`，手动 run 也算。
   - 判断还在跑的条件不变：心跳新鲜的进行中作业；worker 在跑时有排队或进行中的作业。
   - 「刚建好、还没规划出作业」只认定时 run。立即运行在排队锁里建 run、规划完作业才放锁，
     别人看到的没有作业的手动 run 只会是规划出错或进程崩溃留下的，算进去会把下一次立即运行白挡 3 分钟。
   - worker 没在跑时排队作业照旧不算：没人会去跑，算进去会永远挡住。
2. `crawler/runtime.py`
   - `PlanRunBusyError` 的提示按挡住的那一轮说：`busy_run_owner` 给出「上一轮立即运行」或「定时抓取」。
     在等重试时一样把重试提前。
   - `run_plan_once` 的结果加 `workers_active`：这一轮没跑完时，剩下的作业有没有后台 worker 接着跑。
3. `admin/routes_crawler_api.py`：`/tasks/run` 带回 `run_status`、`workers_active`。
4. 前端（`store.ts`、`useTaskActions.ts`、`TaskCardGrid.vue`）
   - `run_status=running` 时不报完成：有 worker 时提示「还在后台抓取」，没有时提示「这一轮没跑完：剩下的任务要等采集服务运行时才会继续」。
     没跑完时先刷新任务卡和「正在抓取」，整份仪表盘等结束推送。
   - 被上一轮立即运行挡住时提示「的上一轮立即运行还在后台抓取，这次不会重复抓」。
   - 批量运行把没人接着跑的单独计数。
5. TG 不用改：被挡住时的消息取自 `user_message()`。

## 验证

- RED → GREEN：
  - 后端 31 个用例先失败：`tests/unit/crawler/test_manual_run_overlap.py`（真实 SQLite 的存活矩阵、立即运行连点两次、
    上一轮在等重试、规划出错留下的空 run），`test_run_once_real_result.py`（`workers_active`），TG / 网页提示，
    `/tasks/run` 带回的字段，以及跟着改名的 3 个用例。
  - 前端 9 个用例先失败：`store.test.ts`、`task-card-grid.test.ts`。
- 回归：采集 / TG / 管理后台采集接口 1076 个，contract 4027 个，前端采集 606 个；vue-tsc、eslint 通过。
- 验证环境 18041（本分支，`CRAWLER_RUN_ONCE_MAX_JOBS=1`、`CRAWLER_HTTP_CONCURRENCY=1`，让后台留下一段），
  浏览器点任务卡，真实抓色花堂：
  - 计划 A（3 个板块）：点一次 1.5 秒返回，`run_status=running`、`workers_active=true`，提示「还在后台抓取」。
    14 秒后再点：`PLAN_RUN_BUSY`，提示「的上一轮立即运行还在后台抓取」，库里这个计划只有 1 个 run。
    这一轮 51 秒后跑完，任务卡更新成「抓到 60 条」，「采集完成 · 入库 60 条 · 任务 3/3」在跑完后才发。之后再点照常另起一轮。
  - 计划 B，采集服务关着（`CRAWLER_ENABLED=0`）：提示「这一轮没跑完：剩下的任务要等采集服务运行时才会继续」，
    TG 通知是「还没跑完」并带同一句。再点照常另起一轮（排队作业没人跑，不挡）。
  - 打开采集服务重启后，worker 领走留下的作业；这时立即运行被挡（`PLAN_RUN_BUSY`，manual），两轮随后跑完。
  - 测试计划已删（连带 runs），验证库没有未结束的作业。
