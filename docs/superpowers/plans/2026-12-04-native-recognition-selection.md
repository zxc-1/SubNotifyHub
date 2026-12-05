# 原生识别和订阅质量修复计划

**目标：** 补齐当前发行包专项核查确认的后端差异，并保留项目的歧义和完整性保护。

**实现边界：** 原地使用 `codex/native-media-backend` 工作树，Python 3.12，沿用任务 JSON、现有扫描/匹配/订阅服务。主代理串行实施，不操作生产或真实通知。

## 1. 质量先于来源

- [x] 在 `tests/unit/media_workflows/test_candidate_selection.py` 增加电影、剧集、手工与自动、获取方式、平分回退测试，证明低质量来源先被选择。
- [x] `services/media_workflows/search/selector.py` 的 accepted 之后排序项改为 `*negative_quality, manual, mode, source_rank, candidate_id`。
- [x] 在真实订阅流水线测试中确认最终入库的是每集最优文件，而非仅展示顺序改变。

## 2. 消息与整组证据进入匹配

- [x] 先在 `test_bot_organization.py` 和 `test_share_analysis_surface.py` 复现提示丢失、容量未传入，新增 matcher 回退/冲突测试。
- [x] `tg_bot/features/share/bot_organization.py` 将 `tmdb_id/season/hint_text/media_type` 交给 `BotOrganization.admit`；校验后的 recognition 数据冻结到任务并传给 share.analyze。
- [x] 新增共享 recognition 模块，扫描完成后分组，解析文件/目录和消息线索；matcher 接受替代标题与类型限定，查询去重、有界回查，仍统一评分。
- [x] 重跑自动整理三策略、分享清单恢复、季集映射、同名和错误年份测试。

## 3. 普通原生入口共享扫描识别

- [x] 增加普通分享与自动分析相同输入的对照；多作品和扫描不完整不得自动绑定单作品。
- [x] 提取 ShareWorkbench 的扫描与整组匹配为共享只读能力，持久任务仍保留分页检查点和完整性合同；普通入口复用同一能力。
- [x] NativeSubscriptionBackend 暴露识别用例，原生分享 gateway 路由到该用例；待选项沿用既有按钮/确认合同，旧后端保持兼容。

## 4. 证据和收尾

- [x] 定向 pytest RED → GREEN，相关媒体与旧分享入口回归，ruff check/format、git diff --check、npm run clean。
- [x] 保留修复前 `project-comparison.json`，记录修复后对照和报告更正。
- [x] 生成原生审计 manifest.json；清理本轮大型临时 ELF/Ghidra 目录，核对无残留探针容器。

定向命令统一前缀：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q`。

## 最终验证记录

- 当前代码定向合并回归：140 passed，0 failed / error / skipped，结果见 `docs/evidence/2026-12-04-mediahelp-native-runtime/project-final-regression.xml`。
- 独立审查追加并修复：S00、逐候选季映射、真实 parser 的 TMDB URL、缓存提取码、未知视频自动订阅、完整清单签名及 `quick_sub:` 共享确认流程兼容。
- 最后完整签名覆盖非最大视频的替换和改名，排序变化不改变签名；旧缓存仍需逐文件身份校验。成功识别保存新映射，URL 中新提取码优先。
- 全仓 `ruff check --no-cache .` 通过；`ruff format --check --no-cache .` 检查 3061 个文件通过；`git diff --check` 通过。
- `verify_results.py` 校验 66 个原版场景及项目修复前后行为通过；修复后 JSON 中的代码 SHA-256 与最终源码一致。
- `npm run clean` 完成，transients clean；本轮 432 MB ELF/Ghidra 临时目录已删除；没有 `mediahelp-audit` 容器残留。
- 未提交、未部署、未改生产数据库和配置。真实 Telegram / 115 / TMDB / 搜索服务联调及总体准确率统计未执行。
