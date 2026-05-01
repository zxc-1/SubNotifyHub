# AGENTS 项目规则（SubNotifyHub）

本文件是 SubNotifyHub 的项目级稳定规则。全局规则负责通用工作方式，本文件负责本仓库的工程边界、验证命令和高风险区域。

## 1. 作用范围
- 目录范围：`/Users/dala/Desktop/项目/0322/SubNotifyHub` 及其子目录。
- 项目类型：以 Python 为主的大型仓库，当前执行口径为 Python 3.12。
- 业务目标：围绕订阅源采集、运行时交付、通知分发和机器人交互保持稳定可验证。
- 已确认项目基线：`pyproject.toml`、`pytest.ini`、`requirements/`、`.venv/`、`tests/`。
- `AGENTS.override.md` 只放当前任务或当前分支的临时覆盖，不应长期覆盖本文件的安全、测试和变更控制底线。
- 本文件保持短而稳定；历史记录、临时计划、长命令流水账和一次性偏好不要写入这里。

## 2. 指令优先级
- 优先级：系统指令 > 开发者指令 > 用户当次明确要求 > 本文件 > 其它参考文档。
- 同级冲突时，选择更具体、可执行、可验证的规则。
- 安全、数据、生产、Git 破坏性操作相关冲突，统一采取更保守策略。
- 若新增子目录专属规则，优先在对应子目录放更近的 `AGENTS.md` 或 `AGENTS.override.md`，不要把所有细节堆到根目录。
- 如果某条规则只适用于一个子系统，优先写到就近目录或对应 skill；根目录只保留跨模块稳定规则。

## 3. 工作流路由
- Q 快速任务：单文件修复、小配置、文案、注释、局部测试，按 `Discover -> Execute -> Verify`，通常不补设计文档。
- S 标准任务：多文件 bugfix、中等功能、局部重构、测试补强，按 `Discover -> Plan -> Execute -> Verify`，先列边界和验证方案。
- C 复杂任务：跨模块功能、共享契约、配置系统、核心流程变更，执行前补设计或计划文档。
- R 纯评审：用户明确要求 review 时，按 `Discover -> Verify`，findings 和风险优先，结论靠后。

## 4. 阶段要求
- Discover：先读相关实现、配置、测试和文档；需要外部事实时只查最小必要来源。
- Plan：明确要改哪些文件、为什么改、先验收什么；复杂任务写入 `docs/superpowers/`。
- Execute：小步修改，优先局部验证；发现边界扩张就回到 Plan。
- Verify：默认顺序为定向 `pytest` -> `ruff check` -> `npm run clean` -> 更广回归；没验证必须明说。

## 5. 项目地图
- 爬虫链路：`crawler/`、`services/crawler/`、`tests/unit/crawler/`。
- 通知与机器人：`notifier/`、`tg_bot/`、`tests/unit/`。
- 用例与领域：`application/`、`domain/`、`services/`。
- 基础设施与集成：`core/`、`settings/`、`integrations/`。
- 文档与设计产物：`docs/`、`docs/superpowers/`。

## 6. 默认命令
- 定向测试优先：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>`。
- `.venv/bin/python3.12` 不存在时退回：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. python3 -m pytest -q <target>`。
- 全仓 lint：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache .`。
- 格式检查：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache .`。
- 清理缓存：`npm run clean` 或 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python3.12 -m tools.check_tree_clean --mode transients --fix`。
- 跑完测试后优先使用：`npm run test:clean -- <target>`，确保测试缓存自动清理。
- Python 项目命令默认在仓库根目录执行，不使用仅适配 Windows 的强制流程作为默认路径。
- `CI=true` 或无交互环境下只运行非 watch 命令；不要启动浏览器、长驻 dev server 或需要人工输入的流程。

## 7. 路径级规则
- `services/`、`application/`、`domain/`：功能修复必须配套最小可复现测试，或说明阻塞原因。
- `crawler/`、`services/crawler/`：优先补 `tests/unit/crawler/` 的定向回归。
- `notifier/`、`tg_bot/`：必须关注消息发送副作用、幂等、重试与用户可见行为。
- `core/`、`settings/`、`integrations/`：改动前先查上下游，必要时扩大验证范围。
- `tests/`：允许新增或调整测试以反映正确行为，禁止为了通过测试削弱断言。
- 测试优先验证行为和边界条件；mock 只用于外部副作用、时间、网络和昂贵依赖，不 mock 掉被测核心逻辑。
- 配置文件只改与任务直接相关字段，避免顺手重排。

## 8. 高风险区域
- 高风险目录：`core/db/`、`core/middleware/`、`settings/`、`services/runtime/`、`integrations/`。
- 高风险业务：订阅状态、通知发送、支付、权限、用户数据、调度、数据库迁移、生产配置、默认部署姿势、CI 门禁。
- 触及高风险区域时，先说明影响面；涉及生产或数据写入时先确认。
- `pyrightconfig.json` 只保留 Pyright 官方支持字段，不写入内部 runner 字段，例如 `scope_only`。
- 新增依赖、删除 Git 跟踪文件、调整测试合同或移除历史交付资产时，必须同步更新相关测试和文档引用。

## 9. 不该碰的东西
- 默认不修改：`.venv/`、`.pytest_cache/`、`.ruff_cache/`、`.tmp/`、`.tmp_e2e/`、`__pycache__/`。
- 默认不修改 `.windsurf/`、本地 IDE 配置、个人凭据、环境密钥，除非用户明确要求。
- 不回滚用户已有改动；发现冲突时先说明。
- 清理垃圾只删除缓存和用户明确授权的冗余文件；不要把“看着乱”的约定配置文件搬走。

## 10. 子代理与并行
- 先区分阻塞主线的任务和可并行侧任务；阻塞主线由主代理直接处理。
- 只读调研可以并行；写任务默认串行。
- 两个写任务不得修改同一文件；同一热点目录或同一核心抽象周边也优先串行。
- 单轮默认最多 3 个子任务，写任务通常不超过 2 个。
- 派发子任务必须写清：目标、允许范围、禁止触碰、预期产出、建议验证、停止条件。

## 11. 文档沉淀
- 跨模块功能或架构调整：补 `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md`。
- 明显超过 2 个实施步骤的复杂任务：补 `docs/superpowers/plans/YYYY-MM-DD-<topic>.md`。
- 小修、小配置、单文件 typo、局部测试补充，不强制补设计文档。

## 12. 交付标准
- 修复类任务至少说明：改动文件、验证命令、验证结果、剩余风险。
- review 类任务按严重程度列 findings，包含文件位置和可复现证据。
- 如果验证失败或无法验证，必须给出真实状态、失败原因和下一步建议。
- 提交前建议跑：`git status --short`、`git diff --check`，并确认没有新生成缓存目录。

## 13. 规则维护
- 只有当同类提醒重复出现、代码审查指出遗漏，或项目约定发生变化时，才更新本文件。
- 每次更新规则时，优先删除过时内容，再补一行新规则；避免规则只增不减。
- 更新规则时顺手确认命令仍存在于 `package.json`、`pyproject.toml`、脚本或测试配置中；不要留下失效命令。
- 适合写入本文件：命令、边界、路径风险、验证口径、项目特有坑。
- 不适合写入本文件：完整 API 文档、聊天风格、历史 changelog、一次性操作步骤。
