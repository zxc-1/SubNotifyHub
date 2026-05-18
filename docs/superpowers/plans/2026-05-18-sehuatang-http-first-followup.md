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

## 当前剩余边界

1. 当前 smoke 是最小 list 级验证，还没扩展到 detail / asset / 全采集链路。
2. worktree 中仍保留 `docs/superpowers/.review_state/sehuatang-http-first.base_sha` 临时流程文件，未清理。
3. 若下一步继续，优先做：
   - 三源 detail 级 smoke
   - 真实任务创建/执行链路 smoke
   - 再决定是否合并回主分支
