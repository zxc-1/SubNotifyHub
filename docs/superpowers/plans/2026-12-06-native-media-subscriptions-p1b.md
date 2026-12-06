# 原生媒体前端 P1b：订阅设置、TMDB 智能目录、订阅海报

- 日期：2026-12-06
- 设计：`docs/superpowers/specs/2026-12-04-native-media-frontend-design.md` 第 6.2 节「设置」、第 9 节 P1b 一行。控件对照后端的 `docs/evidence/2026-12-03-subscription-full-surface.md`、`2026-12-03-subscription-tmdb-audit.md`（在 Codex 工作树，只读）。
- 分支 `feat/native-media-subscriptions-p1b`，工作树 `.worktrees/native-media-subscriptions`（P1a 合并后复用），从 main 9ebd5e79（含 #344、#337、#351、#352）开，推送前 rebase 到 10b69175（#353），下面的提交号是 rebase 后的。
- 用户 12-06 让我合并 #351、#352 后接着做剩下的前端计划；随后又说前端计划的 PR（P1b～P4）不用点名，验证完自己合并、接着做。

## 约定

- 同 P1a：一个任务一个提交，先 RED 后 GREEN，RED 写在进度表；取值先在 Codex 工作树 `git grep` 后端；夹具用后端真实取值。
- 只格式化本 PR 新建的文件和本来就干净的文件。
- 合同 SHA-256 ac4008e8（#351 合并后的 main）。

## 接口

- 设置读写：`GET /config` 拿 `revision` 和 `values`（`MediaConfig`）；`PATCH /config` `{expected_revision, patch}` 深合并（`services/media_workflows/stores/config.py` 的 `_merge`）：字典逐键合并，列表整个替换；`subscription_defaults.cleanup.accounts`、`upgrade_accounts` 整个替换；`subscription_defaults.target` 要同时给 `binding_id`、`root_id`，后端会核验目录。改了 `search_sources` / `search_keywords` 时响应带 `warnings[]`（`source`、`code`）。
- 设置涉及的字段：顶层 `cron`、`timezone`；`subscription_defaults` 的 `target`、`search_sources`、`search_keywords`、`validation_budget`（覆盖全局 `search.validation`）、`enable_rapid`、`source_providers`、`file_filter`、`quality`、`space_guard`、`cleanup`（`archive_cloud`、`archive_strm`、`mode`、`accounts`、`upgrade_cloud`、`upgrade_strm`、`upgrade_accounts`、`inactive_days`）；`organization` 的 `season_directory_format`（五种）、`year_strategy`。
- 每个账号的默认目录：`PATCH /cloud-accounts/{binding_id}` `{expected_revision, default_root_id}`。
- TMDB 智能目录：`GET /organization/legacy-rules`（`revision`、`tmdbDirectoryConfig`：目录名 → `LegacyDirectory`）、`PUT /organization/legacy-rules`（同上带 `expected_revision`，回 `ImportView`）；`GET /organization/reference`（条件字段、标题样式、模板 ID、季目录格式）；`GET /organization/reference/{movie-genres|tv-genres|countries|languages}`；导入 `POST /organization/import`（`document` 是原生或 MediaHelp 格式），导出 `GET /organization/export?format=mediahelp`。
- `LegacyDirectory`：`media_types`、`path`、`priority`（≥1，小的优先）、`conditions`（字段 → 逗号分隔，`!` 开头是排除；`release_year` 写成 `2000-2010`）、`title_style`（`simple` / `with_year` / `with_year_tmdbid` 或自定义）、`rename_template` / `rename_templates{movie,tv}`（18 个预设或自建模板 ID）、`min_file_size_gb` / `max_file_size_gb`。没给的字段和显式 null 不一样，保存时原样带回没改的字段。

## 任务

- T1 订阅海报（B9）：订阅卡片、详情顶部用 `poster_url` / `backdrop_url`，作品搜索和热门优先用 `poster_url`；没有时保持现在的占位和 TMDB 路径。
- T2 接口层：`api/media/organization.ts`（参考、字典、旧格式规则读写、导入、导出）；`api/media/directories.ts` 加账号改默认目录的写意图。
- T3 设置草稿 `features/subscriptions/settings/settingsDraft.ts`：从 `MediaConfig` 取草稿，算改过的字段、拼补丁（按深合并规则），409 后判断冲突，校验（范围照后端），「恢复默认」的草稿，字段中文名。
- T4 设置页 `/admin/subscriptions/settings`：订阅页加二级导航（订阅 / 设置）；分块：默认目标、默认定时、搜索、文件、质量、空间、整理、清理；吸底保存条（改了几项、撤销、保存、恢复默认），409 处理同任务中心设置，保存后显示 `warnings[]`。
- T5 每个账号的默认目录。
- T6 TMDB 智能目录：规则模型（条件拆成包含 / 排除、年份区间、大小 GB），列表和编辑表单，字典，模板和标题样式，整体保存，导入、导出。
- T7 命令面板加「订阅设置」。
- T8 e2e：保存、409、warnings；TMDB 规则增改存；手机不横向溢出。
- T9 验证交付：门禁、截图自查、对临时库后端（用 #351 的造数据命令）联调、推分支、开 PR、等 CI。

## 进度

| 任务 | 提交 | RED | GREEN |
| --- | --- | --- | --- |
| T0 | — | 基线：main 9ebd5e79 的树（#352 合并前在同一棵树上跑过）全量 215 个文件 2376 通过 | — |
| T1 海报 | e489e67f | 海报 4 条用例先失败（抽屉那条实现后补） | 订阅目录 190 通过；变异 4 类全杀 |
| T2 接口层 | 47565355 | 模块不存在 | 3 通过；变异 6 全杀 |
| T3 设置草稿 | eb2a8f55 | 模块不存在 | 7 通过；变异 13 全杀 |
| T4 前的整理 | 6ba4f146（FileFilterFields 抽出）、de2fe00e（按账号覆盖控件） | 后者模块不存在 | 3 通过；变异 5 全杀 |
| P1a 的两个输入框 bug | d9e008b8（打逗号被吞）、953b776f（打不出小数点、显示 NaN） | 各加「重新渲染时接着打」的用例，失败 | 变异 4 + 6 全杀 |
| T4 设置页 | d705a3fd | 设置页 18 个用例先写、组件不存在；草稿 3 个新用例失败 | 61 个文件 529 通过；变异 useSettingsForm 15、SearchDefaults 9 等全杀 |
| T5 账号默认目录 | 71a0556d | 组件不存在；目录选择器 hide-account 用例失败 | 41 个文件 351 通过；变异 13 全杀 |
| 截图自查 | 6777047f（来源列表露出原始原因码，P1a 起就有）、71189cff（排版三处） | 两条用例改成要中文原因，失败；hide-account 不写「账号默认目录」，失败 | 变异 2 + 2 全杀 |
| T6 模型 | 676b0cd3 | 模块不存在；接口少 nativeRules | 21 通过；变异 16 全杀 |
| T6 抽屉 | 184f5d57 | ValuePicker、导入检查、parseValue 先写测试；抽屉先写后测（用变异代替 RED） | 变异 ValuePicker 10、导入 3、parseValue 5、抽屉 11 全杀（1 个等价） |
| T6 页面 | b035a037、fea9d806 | 路由、二级分段 2 个用例先失败；页面和 useSmartDirs 先写后测（用变异代替） | 58 个文件 502 通过；变异 useSmartDirs 9、页面 6 全杀 |
| T7 命令面板 | 7f1bb521 | 2 个用例先失败 | 7 通过 |
| T8 e2e | 6321cd54 | — | chromium 4 个新用例、tasks / subscriptions / nav-native 15 个照旧；mobile-chrome 新用例通过 |
| T9 | e127fc18（覆盖率白名单）、8c5c28b1（联调截到的「同名」闪错） | 后者新用例先失败 | 见下 |

## 偏离设计和取舍

- TMDB 智能目录单独一页 `/admin/subscriptions/smart-dirs`（订阅二级分段的「智能目录」），没放进「设置」：它整表保存（legacy-rules），和设置页底部的保存条是两套保存，放一起容易以为一起存。增、改、删都马上保存整张表。
- 智能目录的版本号是全局配置的（和订阅设置共用）。409 时重新读：规则没变（别处只改了设置）就按新版本自动再发一次；变了就换成最新列表，抽屉留着写明再保存一次。
- 导入只收 MediaHelp 的文件：原生格式会换掉整个整理配置，之后这张表单读不出来。原生规则在别处改过、旧格式读不出来（422）时，页面说明原因和条数（`GET /organization/rules`），可以导入 MediaHelp 文件或清空重来。
- 订阅归 MediaHelp 管时智能目录照样能改（原生的整理和分享转存用它），页面写明 MediaHelp 的订阅用它自己的智能目录；整理功能不可用时整页说明。
- 条件值用 datalist 给 TMDB 字典的建议（「日本（JP）」），按名字或代码找回代码；字典读不到（没配 TMDB）时直接填代码，按字段校验。
- 已知限制：目录名是纯数字（例如「2024」）时，JS 对象会把它排到最前，同优先级的先后可能和原来不同。

## 验证（T9）

- 前端：`pnpm lint`、`pnpm typecheck` 通过；`pnpm test:unit -- --coverage` 227 个文件 2498 通过，覆盖率 88.32%（8c5c28b1 之后全量 2499 通过）；`pnpm build` 通过。
- 合同：`tests/contract` 4553 通过（临时 DATA_FALLBACK_ROOT）。
- 联调：#351 的造数据命令建临时库，起 18051 后端，用脚本登录（密码只从文件读、首登改成随机密码记在临时目录），点一遍：订阅设置保存（来源改自定义、自动归档 30 天）后 `GET /config` 读回；智能目录新增（字典读不到时填 jp 存成 JP）、改目录、导出（version、exportTime、tmdbDirectoryConfig 三项）、删除后读回为空；配置版本号一路递增到 6。截到一个问题（新增保存后抽屉滑出时闪「已经有同名的规则」），已修（8c5c28b1）。临时库、脚本、后端已清掉。
- 截图自查：设置页（桌面、编辑后、手机）、智能目录列表和抽屉（桌面、手机），手机横向不溢出。截图里查出的：来源列表露出原始原因码、验链数字框占位被截、分段按钮撑满一行、账号默认目录那一行重复写「账号默认目录」、勾选框是浏览器默认的蓝色，都已改。
