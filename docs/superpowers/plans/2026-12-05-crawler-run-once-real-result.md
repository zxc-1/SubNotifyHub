# 立即运行的结果按这一轮真实跑完的情况报（2026-12-05）

## 问题（验证环境 18041 + 真实 Telegram 实测）

- 立即运行（TG 按钮、网页「立即运行」）只等 `run_plan_once` 自己那段：预算 120 秒，作业之间才检查。
  采集服务开着时，后台 worker 同时在领同一轮的作业。
- run `72b7e62e`：8 个作业里后台领走 7 个，立即执行跑完自己那 1 个就以 `queue_empty` 返回，
  TG 报「采集完成 · 新增 1」，这一轮 13 秒后才真正结束。
- run `bdaa3f01`：第一个作业就跑了 369.8 秒，`stop=budget_time` 返回、报「采集完成 · 新增 1」；
  剩下 7 个作业在后台又跑了 16 分钟，一共入库 2160 条。
- 「🆕 新增」显示的是 `processed`（立即执行亲手跑完的作业数）；「更新 / 跳过」永远是 0；
  「📂 板块统计」只是计划里选的板块。网页触发时发到 TG 的「采集完成」通知同样如此。

## 改法

1. `crawler/runtime.py`
   - `run_plan_once` 结果加上这一轮 run 的真实状态：`run_status`（`running` 表示还有作业没跑完）、
     `run_summary`（作业表汇总：jobs_total / done / failed / pending / running、saved、errors）、
     `run_duration_s`（run 从开始到结束）。读失败只记告警、不带这几个字段。
   - 新增 `wait_for_run_end`：每 5 秒刷新一次汇总（作业都结束就收尾），直到跑完。
     本进程没有在跑的采集 worker 时不等（`no_workers`）；作业表 30 分钟没变化就不等（`stalled`）。
   - 不改立即执行本身的预算和循环：网页接口的耗时不变。
2. `crawler/notify.py`：`build_crawl_report` 是网页和 TG 共用的结果字段，数字取 run 汇总。
   标题分三种：采集完成 / 有任务失败 / 还没跑完。「新增」改成「入库 N 条」，加「任务 d/t 完成」，
   「板块统计」改名「采集板块」，不再露出内部的 `stop=`。
3. `tg_bot/features/crawler/plan_draft.py`：还没跑完就在后台等它跑完再出结果。
   消息本来就写着「完成后这条消息会更新」。等待期间进度写进同一条消息：第一次马上写，之后内容变了才写、
   最多一分钟一次、不带按钮。
4. `services/crawler/run_handlers.py`：网页立即运行还没跑完时，「采集完成」通知放到后台等跑完再发，接口照常马上返回。

## 验证

- 新用例先在 origin/main 的导出副本上跑出 RED，再在分支上 GREEN：
  - `tests/unit/crawler/test_run_once_real_result.py`：真实 SQLite，后台 worker 用 running 作业模拟。
  - `tests/unit/crawler/test_crawl_report.py`
  - `tests/unit/test_tg_crawler_plan_run.py::test_plan_run_waits_for_background_jobs_before_reporting`
  - `tests/unit/test_crawler_run_handlers_run_plan_once.py::test_run_plan_once_notifies_only_after_the_run_really_ends`
- 采集 / TG 相关回归 902 个通过。
- 真实 Telegram 复测：在 18041 上点一次立即执行，对照转发层日志和验证库的 run 汇总。
