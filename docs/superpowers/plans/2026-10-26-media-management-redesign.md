# 媒体管理重设计 · 实施计划

- 方案：`docs/superpowers/specs/2026-10-26-media-management-redesign-design.md`（第 8 节 6 个决策：用户 2026-10-26 确认「按建议来」）
- 工作树：`.claude/worktrees/media-mgmt`；PR 线性堆叠，每个 PR 基于上一个分支
- 合并：未授权，每个 PR 绿了以后等用户点头再合。合到 main 不会自动出镜像（`release-image.yml` 只有 `workflow_dispatch`），上线要手动跑一次
- 上一个 PR squash 合并后，下一个分支要先 `git rebase --onto origin/main <上个分支最后一个提交>`，再开 PR（见 CLAUDE.md）

## PR1 `fix/media-mgmt-defects`：与设计无关的缺陷（#282，CI 绿，待合并）

后端（子代理）：
- [x] B1 秒传列表：`order=desc`（最新在前）、`status` 支持逗号多值、响应带全量 `status_counts`
- [x] B2 入库监控日志：`range=24h|7d|30d` 按时间窗过滤，`total_count` 为过滤后的总数

前端：
- [x] F1 去重排序：`sort=field:dir` 拆成 `sort_by` / `sort_order`
- [x] F2 秒传：请求 `order=desc`；计数取 `status_counts`、不随筛选塌陷；「成功」含 cleaned
- [x] F3 热榜忽略计数键改为 `chat::list`（与后端一致）
- [x] F4 发现榜单的订阅态与取消订阅按默认会话（pref_chat_id）匹配
- [x] F5 弹窗被 `.legacy-page-*{height:100%}` 撑高
- [x] F6 ProgressDock 被海报盖住（portal 缺 z-index）
- [x] F7 监控配置加载失败时禁止保存（防止默认值覆盖真实配置）
- [x] F8 「添加订阅」弹窗：补入口、只挂一份、提交失败要提示
- [x] F9 编辑规则「只取前 N 条」改回「全部」时发 `top_n: null` 清掉旧值
- [x] F10 扫描进行中改筛选 / 翻页不带运行中任务的 task_id（避免空网格）
- [x] F11 轮询先拿到扫描终态时也刷新列表
- [x] F12 监控日志请求带 `range` + `limit`，与 B2 对齐

## PR2 `feat/media-shell`：共享外壳与 token 层（#283，CI 绿，待合并）
- [x] 模块 tab、统计行、工具条、卡片、抽屉、状态圆点、质量 / 位置徽标；暗色 + 亮色 token
- [x] 去掉 dedup.css / hotlist.css 对 body、topbar 的全局泄漏

## PR3 `feat/media-dedup-redesign`：重复清理（含后端补齐）（#287，CI 绿，待合并）
- [x] 后端：按 media_id 反查 TMDB（片名 / 年份 / 海报）、全量统计、清理只执行 allowed 项
- [x] 前端：组卡片、扫描条、版本对比抽屉、清理预览

## PR4 `feat/media-monitor-redesign`：入库监控
- [x] 后端：日志三个读接口补派生字段 `media_lookup_id`（反查片名 / 海报）、`decided_by`（auto / manual / null）；`GET /monitor/logs` 支持可重复的 `result` 筛选，先过滤再截断
- [x] 前端：统计行（24 小时重复 / 待你确认 / 已处理 / 仅通知 / 已忽略，与分布图同一套分类）、24 小时分布图、待确认卡片（海报 + 新旧版本对比 + 分差 + 推荐高亮）、处理记录（24 小时 / 7 天 / 30 天，标自动 / 手动）
- [x] 前端：设置收进抽屉，阈值按「分」显示（与后端比较的分差一致）；读取设置失败时锁住保存；监控关闭时页面顶部提示
- [x] 删除旧的 ConfigForm / EventTimeline / StatusHero / EventStripe
- [ ] ⚠ 生产没接线（既有问题，未修，待拍板）：`on_media_added` 在测试之外没有调用方，`get_ingest_monitor()` 构造时不带 scorer / notifier。页面在生产上会一直为空，即使接上分数也恒为 0、不会发 Telegram。接线需单独 PR 并先确认
## PR5 `feat/media-hotlist-redesign`：热榜三页（默认规则改名 + 应用到已有订阅；移除地区 / 每日摘要 / 推送策略）
## PR6 `feat/media-rapid-redesign`：秒传（三区 + 分页加载 + 新建转存抽屉；目录选择器放第二批）

## 每个 PR 的验证
- 后端：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>`、`ruff check`
- 前端（`frontend/`，pnpm 需走 `/tmp/pnpm-shim` 或 `corepack pnpm`）：typecheck、lint、test:unit、build、test:e2e（4173 被占用时用 4174 临时配置）
- 视觉：`/tmp/snh-media-redesign/shoot.mjs` 配同一套 fixtures，对比前后截图（暗 / 亮，1440 / 390）
