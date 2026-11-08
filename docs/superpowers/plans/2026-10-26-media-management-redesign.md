# 媒体管理重设计 · 实施计划

- 方案：`docs/superpowers/specs/2026-10-26-media-management-redesign-design.md`（第 8 节 6 个决策：用户 2026-10-26 确认「按建议来」）
- 工作树：`.claude/worktrees/media-mgmt`；PR 线性堆叠，每个 PR 基于上一个分支
- 合并：未授权。push 到 main 会触发 CI 构建并推送生产镜像，每个 PR 绿了以后等用户点头再合
- 上一个 PR squash 合并后，下一个分支要先 `git rebase --onto origin/main <上个分支最后一个提交>`，再开 PR（见 CLAUDE.md）

## PR1 `fix/media-mgmt-defects`：与设计无关的缺陷

后端（子代理）：
- [ ] B1 秒传列表：`order=desc`（最新在前）、`status` 支持逗号多值、响应带全量 `status_counts`
- [ ] B2 入库监控日志：`range=24h|7d|30d` 按时间窗过滤，`total_count` 为过滤后的总数

前端：
- [ ] F1 去重排序：`sort=field:dir` 拆成 `sort_by` / `sort_order`
- [ ] F2 秒传：请求 `order=desc`；计数取 `status_counts`、不随筛选塌陷；「成功」含 cleaned
- [ ] F3 热榜忽略计数键改为 `chat::list`（与后端一致）
- [ ] F4 发现榜单的订阅态与取消订阅按默认会话（pref_chat_id）匹配
- [ ] F5 弹窗被 `.legacy-page-*{height:100%}` 撑高
- [ ] F6 ProgressDock 被海报盖住（portal 缺 z-index）
- [ ] F7 监控配置加载失败时禁止保存（防止默认值覆盖真实配置）
- [ ] F8 「添加订阅」弹窗：补入口、只挂一份、提交失败要提示
- [ ] F9 编辑规则「只取前 N 条」改回「全部」时发 `top_n: null` 清掉旧值
- [ ] F10 扫描进行中改筛选 / 翻页不带运行中任务的 task_id（避免空网格）
- [ ] F11 轮询先拿到扫描终态时也刷新列表
- [ ] F12 监控日志请求带 `range` + `limit`，与 B2 对齐

## PR2 `feat/media-shell`：共享外壳与 token 层
- [ ] 模块 tab、统计行、工具条、卡片、抽屉、状态圆点、质量 / 位置徽标；暗色 + 亮色 token
- [ ] 去掉 dedup.css / hotlist.css 对 body、topbar 的全局泄漏

## PR3 `feat/media-dedup-redesign`：重复清理（含后端补齐）
- [ ] 后端：按 media_id 反查 TMDB（片名 / 年份 / 海报）、全量统计、清理只执行 allowed 项
- [ ] 前端：组卡片、扫描条、版本对比抽屉、清理预览

## PR4 `feat/media-monitor-redesign`：入库监控
## PR5 `feat/media-hotlist-redesign`：热榜三页（默认规则改名 + 应用到已有订阅；移除地区 / 每日摘要 / 推送策略）
## PR6 `feat/media-rapid-redesign`：秒传（三区 + 分页加载 + 新建转存抽屉；目录选择器放第二批）

## 每个 PR 的验证
- 后端：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>`、`ruff check`
- 前端（`frontend/`，pnpm 需走 `/tmp/pnpm-shim` 或 `corepack pnpm`）：typecheck、lint、test:unit、build、test:e2e（4173 被占用时用 4174 临时配置）
- 视觉：`/tmp/snh-media-redesign/shoot.mjs` 配同一套 fixtures，对比前后截图（暗 / 亮，1440 / 390）
