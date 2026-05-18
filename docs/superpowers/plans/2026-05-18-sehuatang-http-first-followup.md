# Sehuatang HTTP-first Follow-up (2026-05-18)

## 已完成

1. `sehuatang` safe gate HTTP replay：命中 `_safe` 门页后可在 HTTP 层单次 replay。
2. gateway/session：success-only canonical bundle 已保留，失败态不覆盖成功态。
3. 新增根因修复：
   - safe gate 页面缺少 `safeid` 时，不再卡死在 HTTP；现在会标记 `http_retry_exhausted=true`，允许后续 fallback。
   - 提取到 `safeid` 时，除 `state["safeid"]` 外，也同步落到 `state["site_state"]["safeid"]`，供 state bundle 下游复用。
4. safe gate 识别放宽：不再强依赖 `var safeid=`，避免无 `safeid` 的门页漏判。

## 横向审计结论

### x1080x
- 当前 `web_access.detectors` 已有 source-specific positive content gate。
- `has_x1080x_positive_signal()` 已覆盖 detail/list 基本误判边界。
- 本轮未发现与 `sehuatang safe gate replay` 同类的 HTTP replay 漏洞。

### t66y
- 当前 detail/list/rmdown 访问 blocker 与正向内容识别已有回归。
- 本轮未发现与 `sehuatang safe gate replay` 同类的 fallback gating 问题。

## 真实 smoke 结果

- `sehuatang` list smoke：`HTTP -> success`
- `t66y` list smoke：`HTTP -> success`
- `x1080x` list smoke：`HTTP -> stealth fallback -> success`

补充修复：

1. `scripts/smoke_test.py` / `GatewayService.report()` 链路原先会被 session state 中的 `datetime` 卡住，导致 JSON 报告无法序列化；现已修复。
2. `x1080x` 真实 stealth 挑战解题后，`page.reload()` 可能抛出 `net::ERR_ABORTED / frame was detached` 噪音异常；现已按“clearance 后可恢复 reload abort”处理，不再污染主链路。
3. `t66y` 按日发现原先误用最后回复时间 `a.f10` 过滤当天数据，会把 19 年前的置顶公告当作当天新帖，随后 detail 阶段因无 magnet 失败；现改为优先使用发帖/楼主时间，只有缺失时才回退最后回复时间。
4. `x1080x` 的 `cf_hard_challenge` 原先会在第一个 stealth backend 被终局化，导致 profile 中配置的第二个 stealth backend 没机会接管；现允许同一 stealth backend chain 内继续尝试下一个 backend，同时 `cf_hard_challenge` 不再因为 `challenge_clearance_seen=true` 而保留未解开的坏 session。

## 追加真实验证（2026-05-18）

- `sehuatang` 真实 `run_plan_once` 最小落库 smoke：`saved=30`，`public.article/article_meta/article_flags` 均写入 30 条。
- `t66y` 修复前真实全量落库 smoke：误抓 `https://t66y.com/htm_data/0612/9/5877.html` 老置顶公告，`status=failed`，错误为 `t66y 详情页未解析到 magnet`。
- `t66y` 修复后真实全量落库 smoke：`processed=16`，`failed=0`，`discovered_items.status=materialized` 共 14 条，`notice_hits=[]`。
- `x1080x` 修复后真实 list smoke：`HTTP -> stealth(cloakbrowser) -> success`，`challenge_seen_in_chain=true`，最终 `page_state=success`。
- 最终三源 list smoke：
  - `sehuatang`：HTTP success，`status=200`
  - `t66y`：HTTP success，`status=200`
  - `x1080x`：HTTP challenge 后 stealth success

## 1-3 收口验证（2026-05-19）

### 1. `x1080x` detail / asset / full-chain

- detail smoke：`candidate_count=20`，`detail_ok=1`，`detail_failed=0`。
- 关键链路：`archive -> detail -> archive_retry_after_detail`；首次 archive `transport_error`，detail 成功建立可读 session 后 archive retry 成功并解析 magnet。
- 解析结果：`magnet_len=74`，`cover_url` 有值，`preview_count=7`。
- full-chain + asset：`planned=1`，`processed=4`，`failed=0`；`public.article/article_meta/article_flags=3/3/3`；封面文件实际落地 3 个。
- 证据目录：`var/debug/smoke-20260518/x1080x-detail-after-archive-retry/`、`var/debug/smoke-20260518/x1080x-full-chain/`。

### 2. 三源 detail 级 smoke

- `x1080x`：`detail_ok=1`，`detail_failed=0`，链路见上。
- `sehuatang`：`candidate_count=30`，`detail_ok=1`，`detail_failed=0`，HTTP 直连 detail 成功，`magnet_len=60`，`cover_url` 有值。
- `t66y`：`candidate_count=3`，`detail_ok=1`，`detail_failed=0`，链路为 `detail -> rmdown_page -> rmdown_magnet`，`magnet_len=915`，`cover_url` 有值，`preview_count=2`。
- 证据目录：`var/debug/smoke-20260518/sehuatang-detail/`、`var/debug/smoke-20260518/t66y-detail/`。

### 3. 真实任务创建/执行链路 smoke（隔离 DB）

- `sehuatang run_plan_once`：`planned=1`，`processed=1`，`failed=0`，`stop_reason=queue_empty`；`public.article/article_meta/article_flags=30/30/30`。
- `t66y run_plan_once`：`planned=2`，`processed=5`，`failed=0`，`stop_reason=budget_jobs`；`public.article/article_meta/article_flags=3/3/3`，剩余 `detail_queued=12`。
- `x1080x run_plan_once`：`planned=1`，`processed=5`，`failed=0`，`stop_reason=budget_jobs`；`public.article/article_meta/article_flags=4/4/4`，剩余 `detail_queued=16`。
- 本轮 smoke 全部使用隔离路径：`var/debug/smoke-20260518/<source>-run-plan-once/`，未写入正式 `crawler.db`。

## 最终收口验证（2026-05-19）

### 子代理 review 处理结果

- 子代理 review 未发现 Critical。
- 已处理 Important：`t66y` 发帖时间戳原先通过 `datetime.fromtimestamp()` 依赖宿主机本地时区；现固定按站点语义时区 `Asia/Shanghai` 解析，避免 UTC/非上海部署漏掉当天凌晨帖子。
- 已处理覆盖缺口：`cf_hard_challenge` unresolved session 测试增加 reopen 断言，确认下一次请求不会复用坏 session。

### 运行时 retry 边界修复

- x1080x 全量预算 smoke 首次暴露：discover 遇到瞬时 `transport_error` 后，`run_plan_once` 已把 job 标为 pending + delayed retry，但随后因当前没有 ready job 直接返回 `queue_empty`。
- 已修复：`run_plan_once` 在同一个 run 里仍有 delayed pending job 时，会在预算内等待最近 `run_after` 后继续轮询，而不是误报队列空。
- 已补回归：`tests/integration/test_crawler_main_loop_flow.py::test_run_plan_once_waits_for_delayed_retry_before_declaring_queue_empty`。

### 全量预算 smoke 结果

- `t66y run_plan_once`：`planned=2`，`processed=17`，`failed=0`，`stop_reason=queue_empty`；`public.article/article_meta/article_flags=15/15/15`，`discovered_items.status=materialized` 共 15 条。
- `x1080x run_plan_once`：`planned=1`，`processed=21`，`failed=0`，`stop_reason=queue_empty`；`public.article/article_meta/article_flags=20/20/20`，`discovered_items.status=materialized` 共 20 条。
- `sehuatang run_plan_once`：前序已跑到 `queue_empty`；`public.article/article_meta/article_flags=30/30/30`。

## 当前剩余边界

1. 本轮网络 smoke 均为当前站点状态下的真实验证；后续站点侧 CF/线路状态变化仍可能导致临时 `transport_error`，但 run 内 delayed retry 已不再被误判为空队列。
2. 本轮临时 smoke 脚本与 debug 证据目录仅用于验证，收尾清理时不纳入提交。
3. `AGENTS.override.md` 是项目临时覆盖文件；因其为 Git 跟踪文件，本轮未擅自删除，若要删除需单独确认。
