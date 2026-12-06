# 原生媒体后端独立完整：实施计划

设计：[2026-12-06-native-media-standalone-design.md](../specs/2026-12-06-native-media-standalone-design.md)

只做后端；前端归另一个会话。每个 PR 从最新 origin/main 开分支，改动前先写失败用例（RED），改完转绿（GREEN）。合并要用户点名。改了 `/api/media` 合同的 PR 自带重生成的 `frontend/src/types/media.generated.ts`，开 PR 前给前端会话发消息。

## PR 顺序

| PR | 分支 | 内容 |
|---|---|---|
| A | `refactor/native-media-standalone-a` | 启动自动建库 / 升级 / 生成密钥；迁移合成基线；删导入、接管、cutover-check、`legacy_schedule_review` |
| C1 | `fix/native-media-scheduling` | 问题 1、3、4；结果超限截断；开洗版不暂停；网页新建订阅默认定时 |
| C2 | `fix/native-media-subscription-scan` | 问题 2：只扫订阅自己的目录 |
| C3 | `fix/native-media-recognition` | 问题 7（生活事件）、8（集号写法） |
| C4 | `fix/native-media-delivery` | 问题 5（Emby 回调）、6（通知重发） |
| C5 | `fix/native-media-cloud-receipts` | 问题 9：结果不明只挡同一路径、自动再核对、人工重新核对和确认没做成 |
| C6 | `fix/native-media-staging-cleanup` | 订阅转存、复制整理用完的暂存目录删掉 |
| C7 | `fix/native-media-share-transfers` | 同一分享的文件合并成一次转存 |
| D1 | `feat/native-media-runtime-services` | Emby 代理随主服务启动；清理任务定时跑；任务中心不依赖原生就绪；STRM 任务扩展名可配 |
| D2 | 待定 | re0 / 点 115 接口模式和积分解锁、网页搜索模式：先查清能不能在容器里用再定 |
| E | 不开 PR | 真实环境验收（设计文档「验收」一节） |
| B | `refactor/drop-mediahelp-integration` | 删 MediaHelp 老接入和双后端开关；和前端会话同步发 |

C1–C7 互相不改同一个文件时各自从 main 开；撞文件就等前一个合并后再开。

## PR A 步骤

1. RED：运行时用空目录启动应当 ready（现在报 `MEDIA_SCHEMA_REQUIRED`）；落后一个版本的库启动后自动升级且 `backups/` 有批次；有密文缺密钥仍报 `MEDIA_KEY_MISSING`；只读进程（`background=False`）不建库。
2. GREEN：`migration_backup.prepare_database()`（库是最新就不拿排它锁；否则排它锁内备份 + 升级），运行时 `_open_storage` 在服务进程里调用它，密钥用 `MediaSecretVault.initialize`。
3. 基线：脚本重放 001–019 导出结构，去掉导入表和接管取值，`SCRIPTS = ("001_baseline.sql",)`；`_apply` / `_backup_version` 的「版本 ≥ 4 才校验数据」改成每步都校验。
4. 删代码：`admin/routes_media_imports.py`、`application/usecases/media_workflows/imports.py`、`services/media_workflows/library/legacy_import*.py`、`legacy_adoption.py`、`stores/legacy_links.py`、`legacy.*` 任务、`strm_adopt` 计划和写入器里的接管参数、`tools/media_workflows_maintenance.py cutover-check`、对应错误码文案。
5. 测试：删只测导入 / 接管 / 旧版本升级的用例；迁移机制的用例改用基线 + 测试用的第二个脚本。
6. 文档：`docs/superpowers/runbooks/native-media-backend.md` 改成「启动自动准备」，删导入、接管、切换核对章节。
7. 验证：`tests/unit/media_workflows tests/integration/media_workflows tests/contract` 全绿；`MEDIA_CONTRACT=… pnpm gen:media-types` 后契约用例通过；ruff；`npm run clean`。

## 部署时（用户说部署再做）

1. 备份生产 `/data/media_workflows/`（库、keyring.json、backups/）到容器外。
2. 挪走旧库目录（v004 历史，新代码报 `MEDIA_SCHEMA_MISMATCH`），新镜像启动后自动建库。
3. MediaHelp 在原生验收通过前保持运行；`MEDIA_SUBSCRIPTION_BACKEND` 先不切。
