# Python Rapid 实现与验收记录

日期：2026-10-25。基线：`6bc9bb1bf133902ac79be7208f3b947348402bdb`。实现位于独立工作树 `/Users/dala/.codex/worktrees/2468/SubNotifyHub`，主仓库与旧工作树的用户改动未覆盖。

## 结果与范围

默认 runtime、管理台分享浏览／选择／目录、Telegram、任务与批次生命周期已接到同一 Python 链路。九来源 registry 直接使用 Python 来源客户端；115 Cookie 目标复用 `p115client` 和 `p115oss`。OpenList HTTP、传输、能力探测与配置接线被退役，旧 115 Open 不再执行；历史数据模型及报告解析继续可读。

无新增生产依赖、Go 调用、数据库 schema／生产配置迁移。来源凭据和任务密码加密存入原 Rapid JSON KV，密钥与缓存位于独立运行目录。用户分两批在 `/Users/dala/Desktop/test-share.rtf` 提供九来源样本，授权自行创建 115 `test` 目录，并允许在本机 OpenList 配置缺失的登录材料；九来源及真实 115／OSS 管理入口验收已完成。该阶段未暂停服务或发送 Telegram；后续经用户明确授权暂停生产，使用现有生产 TG／115 凭据启动隔离开发实例，完成真实机器人验收，记录见末节。生产配置与数据库未修改。

## 固定上游依据

只读 GitHub 源码固定到以下提交，避免随主分支变化。签名／加密沿用已有 Python SDK，客户端 secret 或账号材料没有从上游复制。

- OpenList：[`0497ee853853eff5fc0ada9f21684a990887de83`](https://github.com/OpenListTeam/OpenList/tree/0497ee853853eff5fc0ada9f21684a990887de83)。
- PowerList：[`83060616b6d34ee034f30d656d49884c164aa1ea`](https://github.com/power721/PowerList/tree/83060616b6d34ee034f30d656d49884c164aa1ea)。

| 环节 | 上游文件／锚点 | Python 修补与验收 |
| --- | --- | --- |
| 115 | OpenList `drivers/115/driver.go:172`、`util.go:116,201` | SHA1、128 KiB preid、`U_1_{cid}`、7/701 包含末字节的 proof；错误优先；真实 file ID／pickcode与目标元数据核验 |
| 阿里 | OpenList／PowerList `drivers/aliyundrive_share`、`drivers/aliyundrive_open`、`drivers/aliyundrive/util.go` | 分享读取、账号 drive/identity、保存副本 ID与隔离目录；清理前核对账号归属及空目录，202 异步回收继续查询确切目录 ID，丢失删除回执只读确认 |
| 百度 | PowerList `drivers/baidu_share2/driver.go`、`drivers/baidu_netdisk/util.go:219–228` | verify／BDCLND 后读取标准分享列表；自分享原件核验后复制；官方 filemetas → PCS HEAD → CDN，刷新只请求官方 OAuth，保留下载 User-Agent 并隔离账号 token |
| 夸克／UC | PowerList `drivers/quark_uc_share/util.go:224,287,545,644–768,1494–1555`；OpenList `drivers/quark_uc/util.go`、`meta.go` | 默认先读原件直链；仅明确能力不足时保存，补齐 `pdir_fid`／`exclude_fids`／`pdir_save_all`；已有保存 intent 优先恢复，核验新 file ID、目标目录与滚动 Cookie CAS |
| 123 | OpenList／PowerList `drivers/123_share/util.go`、`driver.go`；PowerList `drivers/123/util.go` | 匿名下载 API、流量／登录错误分类、Page+1、空页／Next=-1终止；完整核验账号原件后才用 account download_info；base64 params、210／302／JSON二跳、下载域与头部边界 |
| PikPak | OpenList／PowerList `drivers/pikpak_share/util.go`、`driver.go` | `.net` API、设备／captcha 匿名分享、root 空 parent_id、code 9验证码恢复一次、pass_code_token更新、数字字符串 size 归一、只选原件 web_content_link；不将 GCID 当作 SHA1 |
| 天翼 | PowerList `drivers/189_share/util.go`、`drivers/189_tv/help.go`、`drivers/189pc/extension.go:669` | `/t/` 分享与 session 签名、官方 `uMd5` 身份、门户／ctyunxs 原件下载、保存任务轮询与副本定位；删除恢复只读确认 `FileNotFound`，未知回执不重发 |
| 迅雷 | PowerList `drivers/thunder_browser/driver.go:468,804`、`util.go`／`thunder_share` | 官方 `sub`／`ACTIVE` 身份，按 mkdir／copy／download／trash 操作申请 captcha；自分享原件核验后 batchCopy，兼容嵌套 mkdir 与异步任务回执，清理 scope 不交换 OAuth |
| 光鸭 | PowerList `drivers/guangya`／`guangya_share` | 现有授权、分享树、原件链接、临时保存及明确副本定位；自分享与未知回执恢复保持既有受管合同 |

协议 fixture 是合成材料，匹配参考请求／响应形状；九来源另有项目入口的真实样本验收记录，账号、匿名分享和网络条件按下文区分。

## RED → GREEN 证据

实现修改前先新增或执行失败复现，再最小修补。旧实现本来已正确的行为仅做通过验证，不冒称 RED。报告中的历史失败已被后续定向通过替代。

| 问题／验收条件 | 失败证据 | 对应回归 |
| --- | --- | --- |
| 115错误不能变成功，7/701 proof按 inclusive range | 错误成功形状、proof字段／大小写断言失败 | `test_python_115_protocol.py`、`test_115_strategy.py`、`test_python_115_writer.py` |
| 已知SHA1不全文下载，缺hash／miss只下载一次 | 无range已知SHA1提前读全文、哈希被下载内容覆盖、hash期间取消仍写目标 | `test_python_runtime.py`、`test_python_115_writer.py` |
| 目标receipt先持久再verify，失败后只核验不重交付 | verify=False时checkpoint为空，重试创建第二个目标 | `test_rapid_receipt_is_saved_before_temporary_verify_failure_and_retry` |
| OSS完成intent与未知结果 | 完成回执丢失重复complete；删除FAILED任务丢缓存／上传定位 | `test_native_oss_lost_completion_receipt_stays_unknown_without_recompletion`、`test_failed_task_delete_cleans_upload_and_spool_before_removing_record` |
| 空文件普通上传 | multipart init与空parts complete仍被执行 | `test_zero_byte_ordinary_oss_upload_uses_one_put_and_protects_receipt`：单次PUT与未知回执保护 |
| 来源协议 | 123 Next当Page／漏页；PikPak错域／验证码／转码；Quark错误download／没poll；百度／天翼／迅雷保存定位合同不符 | `test_python_{pan123,pikpak,quark,baidu,cloud189,thunder}_protocol.py` |
| 阿里副本和目录清理 | 无principal sweeper直接失败、清file后folder仍残留 | `test_python_aliyun_protocol.py`、管理入口集成 |
| 过期／缺失提取码不阻断受管副本清理 | delivered receipt成功但cleanup调用0 | `test_delivered_receipt_cleans_managed_copy_without_share_password` |
| 同选中ref去重 | 管理入口重复ref创建2任务 | `test_native_duplicate_selected_ref_creates_and_uploads_once` |
| 多实例credential／secret CAS | revision分离读写均成功、stale replacement／rollback误删、首建密钥竞争 | `test_python_credentials.py` |
| 密码替换崩溃后重试清理 | pointer=B/task=A，重试C后A密文残留 | `test_crashed_secret_replacement_then_retry_removes_all_previous_refs` |
| 并发任务重试 | B延迟提交覆盖C成功任务，任务引用已删除B | `test_concurrent_retry_cannot_overwrite_winning_secret_or_task`：内存与双SQLite实例 |
| 重试入队失败与取消竞争 | 用户cancel成功后补偿改成FAILED | `test_retry_enqueue_failure_preserves_concurrent_cancellation` |
| 重试竞争后的资源／取消状态 | loser补偿释放winner owner并恢复旧cancel marker | `test_losing_retry_preserves_winner_resource_owner_and_cancel_marker`：内存与双SQLite实例 |
| 原生受管重试入队失败 | 内存方法误归属导致AttributeError覆盖原异常／owner未释放 | `test_managed_retry_enqueue_failure_releases_owner_and_preserves_error`：内存与SQLite |
| admin请求字段／坏JSON | 错类型或坏JSON返回500，OpenAPI无body schema | `test_python_share_requests.py`：422 envelope／无runtime访问／无secret echo |
| admin密钥失败 | key缺失或密文损坏返回500 | `test_admin_credential_key_failure_is_stable_and_never_replaces_ciphertext`：503明确code／不替换密文 |
| 失败任务密码与取消／重试竞争 | 失败后密码被清除，重启重试无法读取；旧取消清理能删除新重试密码 | `test_python_secret_retry.py`：内存／SQLite 重启重试与原子 CAS 清理 |
| 夸克直链与保存恢复 | 保存字段缺失；已有未绑定保存 intent 被直链绕过 | `test_python_quark_protocol.py`、`test_quark_share_client.py`：零副本直链、明确拒绝后保存、pending 不重复保存 |
| 百度真实分享与官方下载 | 带密码列表字段不符、自分享 transfer 不适用、Cookie DLNA 返回 31329；官方 token 或 User-Agent 处理不正确 | `test_python_baidu_protocol.py`、`test_python_baidu_official.py`：官方刷新、原件／回执核验、resolve 后复用旋转材料、PCS／CDN token 边界 |
| 123 真实下载协议 | 匿名 API／大小写字段／CDN 域不符；自分享原件不能通过 account 下载 | `test_python_pan123_protocol.py`、`test_python_pan123_self.py`：匿名材料边界、错误分类、精确原件匹配与 210 JSON 跳转 |
| 迅雷身份／写入回执与清理 | `sub` 被误判为无身份，嵌套 mkdir 回执无法定位，保存／清理缺少操作 captcha | `test_python_thunder_protocol.py`、`test_python_auth_envelopes.py`：身份一致性、batchCopy、异步回执与 cleanup scope |
| 已清理来源的下一次重试 | 已 done 的旧资源、无 snapshot 时仍阻断新 lifecycle | `test_native_provider_wire_contracts_long_tail.py`：百度／天翼／迅雷重新创建资源 |
| 天翼短链与账号身份 | `/t/7n2myiVrIri2` 被拒绝，官方 `uMd5` 被误判无身份 | `test_provider_detector.py`、`test_python_cloud189_protocol.py`：短链／旧 query 兼容、官方身份与变更拒绝 |
| UC 匿名读取及账号租约 | 可匿名直链却提前拒绝；初始匿名分支跳过旧 resolver 的既有 lease | `test_python_quark_protocol.py`：无 Cookie 直链、能力不足先停止保存、既有账号租约优先；匿名管理入口集成 |
| PikPak 匿名／root／size | 设备 captcha 已有效却要求 OAuth；root 返回 404／error 5；数字字符串 size 被判内容变更 | `test_python_pikpak_protocol.py`：设备验证码边界、空 parent_id、provider resolve → content；匿名管理入口集成 |
| 天翼官方下载域 | 官方 302 指向 `media-qhxn-fj-person.qh6oss.ctyunxs.cn` 被拒绝 | `test_official_saved_download_allows_ctyunxs_original_redirect`：允许该后缀并验证 CDN 无 Cookie／SessionKey |
| 天翼删除回执恢复 | `folder_requested` 即使确切 ID 查询 FileNotFound 仍停在待核验 | `test_python_cloud189_cleanup_recovery.py`：内存及重建 SQLite store，缺失才完成；对象存在、认证错误、坏回执不重发删除 |
| 阿里异步目录回收 | 实际 batch status 202 但对象已 trashed 仍报失败 | `test_async_folder_recycle_requires_confirmed_remote_absence`：确认回收才完成，未消失保留 requested |

局部结构提取只在行为基线通过后执行，保留请求顺序、CAS和错误分类。复杂度门禁RED中的超标函数已局部拆分，阈值／noqa未变。

## 项目入口集成

`tests/integration/test_netdisk_rapid_fake_server.py` 使用真实 FastAPI router、默认九provider、worker、executor、spool和115 writer；只替换外部HTTP／SDK／OSS边界，不替换用例或provider核心。

覆盖九来源×OpenList配置为空／不可达、分享读取和选择提交、已知SHA1命中无全文下载／普通上传、缺hash／miss下载一次、目标回执／目录核验、目录batch、去重、取消、受管副本清理。六来源上传中断后撤销全部source HTTP，重启只用持久spool与upload ID；OSS分片中断恢复列parts并继续尾片，完成回执丢失不重complete。

## 前轮实现验证快照

- 全Python unit：`5722 passed, 5 skipped`，289.55秒；收尾新增回归随后按影响范围重跑。
- 全合同：`3766 passed`，104.36秒；其后CAS改动的Rapid合同与broad-exception联合 `125 passed`；最后补偿改动后相关合同 `74 passed`。
- 最新相关Python／Telegram／runtime／admin／九来源集成：`1474 passed`，26.71秒；最后新增两项受管入队失败分支与同组回归 `113 passed`，原生入口／并发／凭据／恢复联合 `95 passed`。
- 前端定向：13文件 `159 passed`；完整 `vue-tsc --noEmit`、相关ESLint通过；Vite生产构建通过。
- 完整前端最终验收：在 `/tmp` 按原 package/workspace/lockfile使用临时 `pnpm@11.9.0` 安装（`--frozen-lockfile --ignore-scripts`），正确应用已有braces补丁；98文件 `856 passed`，包含20项braces安全测试。coverage门禁通过：Statements 77.49%、Branches 68.23%、Functions 80.25%、Lines 78.96%。全前端ESLint、vue-tsc、Vite构建和OpenAPI生成一致性均通过。此前共享主仓库node_modules的 `838 passed, 18 failed` 已定位为该环境缺补丁，被此隔离安装结果替代；仓库package／lock／依赖声明未修改。
- 全仓Ruff、局部modularity（默认1200行／160行函数／C901≤12）、分层baseline和diff检查均已跑；最终检查全部通过（139 个修改／新增 Python 文件格式检查）；清理后状态见追加。

前轮命令（工作树根目录，复用原Python环境）：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m pytest -q -o addopts='' tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py --tb=short
```

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m ruff check --no-cache .
```

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt
```

## 真实验收与剩余风险

隔离验收目录为 `/Users/dala/.codex/rapid-verification/SubNotifyHub-20261025`，权限为 700。九来源从管理 API 的分享浏览、文件选择进入默认 registry、runtime、worker、executor 和 115 writer；只 override 本地验收鉴权，来源 HTTP、115 SDK 与 OSS 均为真实调用。OpenList 配置为空，执行链路不请求 OpenList。此处记录的是管理 API 验收阶段，当时未启动另一项目服务或触发 Telegram 通知；后续真实 TG 阶段见末节。

115 验收目录名称为 `test`，CID 为 `3547616818325620298`。用户提供的九份分享均为 `IMG_0617.HEIC`，大小 `4,796,050` 字节，最终 SHA1 为 `FFA1E99CB8D3D31F5701A3B0997EAD36D0A38E89`。

| 来源 | 真实任务 ID | 结果 |
| --- | --- | --- |
| 夸克 | `netdisk-rapid-4c33ec023422466080a0d26cc982e78c` | `success`／`target_hash_rapid` |
| 百度 | `netdisk-rapid-3aaad085dfb34748bfc50af6bff28b27` | `success`／`target_hash_rapid` |
| 123 | `netdisk-rapid-660c3b09b30f49f581bea7a1dfa242c7` | `success`／`target_hash_rapid` |
| 迅雷 | `netdisk-rapid-930e3c1ba678489cbb464b35725fe7a7` | `success`／`target_hash_rapid` |
| 光鸭 | `netdisk-rapid-42639db7f86344c2bece318f09149e00` | `success`／`target_hash_rapid` |
| 阿里 | `netdisk-rapid-04664c4c63a34db58d029f90f5efd84c` | `success`／`target_hash_rapid` |
| UC | `netdisk-rapid-fbe5d4ded6a44dd384b29648ae61c183` | `success`／`target_hash_rapid` |
| PikPak | `netdisk-rapid-83cb64cafa0847149353e34c19e38926` | `success`／`target_hash_rapid` |
| 天翼 | `netdisk-rapid-88a0412e2ee64b6296af39b9cab0b6cf` | `success`／`target_hash_rapid` |

九份内容相同，115 复用目标文件 ID `3547621225717040192`；再次查询确认其名称、大小、SHA1 与父 CID 全部正确。阿里从可信原件／副本元数据取得 SHA1，只读取 128 KiB preid 和服务器 proof 两个范围，未全文下载或普通上传。其余八来源没有可信 SHA1，成功执行先流式读取一遍计算 SHA1，再命中 115；HTTP 记录的 5 次 body 请求是分块读取一遍。PikPak `hash` 为 GCID，未当作 SHA1 使用。miss 复用缓存的行为由定向和项目入口集成测试覆盖。

普通上传另用新随机本地文件 `ordinary-upload-verification.bin` 验证，经同一管理 router／runtime／executor 调用真实 115／OSS：任务 `netdisk-rapid-70f765210ed34d1e8c4cc5e3315cac2c` 为 `success`／`target_native_upload`，来源全文读取计数为 1。目标 ID `3547656810108290251`，大小 `1,048,833` 字节，SHA1 `7F802F490153DFC4861E51F06CF426F6509EA1A2`；最终再次只读核验文件 ID、名称、大小、SHA1 和同一 `test` CID 全部一致。该项来源是本地 fixture，不计作另一个真实网盘来源。

登录材料来自用户授权的本机配置，仅加密保存到隔离验收 runtime。123 已扫码确认登录；本机 OpenList 的独立 `123Pan`／`ThunderBrowser` 验收挂载仅用于登录 bootstrap，原挂载与 PowerList 数据库未修改。Python 传输不依赖这两个挂载。百度使用账号已有官方 client／refresh 材料通过 `openapi.baidu.com` 刷新，不请求第三方 renew 服务；分享链接、提取码、Cookie、token 与密码不写入仓库文档。

阿里从本机已有 Web token 材料使用官方 API；天翼从已有 TV 授权直接请求官方会话接口取得 session key／secret，再用 Python 签名完成保存、下载及清理。UC 匿名分享无需 Cookie；PikPak 使用独立设备与官方 captcha，无账号 OAuth，验证码算法对照上游，相关材料加密保存，未硬编码真实凭据。

PikPak 的本机 Surge 规则将 `dl-*.mypikpak.com` 分到 DIRECT，直连和最初的代理请求头路由均发生 TLS 连接失败；检查实际连接后，仅验收期间添加一条 `DOMAIN-WILDCARD,dl-*.mypikpak.com,Glados` 临时规则，经现有本机 HTTP 代理完成五块原件读取。验收后精确移除此规则并确认没有临时规则，持久配置和项目代理设置未修改。该网络条件是本机验收限制，项目部署环境仍须能连通 PikPak 原件下载域。

天翼成功读取后，验收脚本的 150 秒等待超时；项目已保存 115 目标回执，重启管理入口只查询核验该回执，body 请求为 0，没有重复保存或上传。来源目录已远程删除，最初清理 record 为 `folder_requested`；修复后按确切 file／folder ID 查询 `FileNotFound`，回填 `folder_deleted` 与 `done`，恢复删除请求计数为 0。验收脚本等待扩为 300 秒，并用文件锁保证共享 runtime.db 的验收实例顺序运行。早期 UC 的两实例缓存冲突作为验收脚本失败保留，不冒称项目成功或一次下载；顺序重试成功执行读取一遍。

最终通过管理入口重新读取九来源原件，文件 ref、名称与大小正确。百度、迅雷、光鸭、天翼受管副本均清理为 `done`，各专用临时父目录为空。阿里受管副本和目录在回收站，精确 ID 复核通过；额外创建的空目录仅用于确认真实 202 回收形状，亦已回收。123、UC、PikPak 未创建副本；夸克最终走原件直链，早期失败留下的受管空目录先按确切 FID、父目录与空目录证据核验，再登记清理 intent、删除并只读确认消失，资源为 `done`；保留原 `save_phase=submitting` 历史，不伪造保存成功。最终复核时光鸭 access 已过期，以现有官方 refresh 换取新材料并核验原件和临时目录，材料只写隔离验收 runtime。115 交付与来源原件均保留，spool 中无文件。

真实证据保留为 `{provider}-result.json`、`originals-final-verification.json`、`nine-sources-final-verification.json`、`quark-empty-folder-cleanup.json`、`aliyun-cleanup-verification.json`、`aliyun-empty-folder-protocol.json`、`cloud189-cleanup-verification.json`、`pikpak-network-verification.json`、`ordinary-upload-result.json` 和 `ordinary-target-final-verification.json`，位于隔离验收目录。本地随机原文件、`runtime.db` 与 `.rapid_credentials_key` 作为恢复及审计材料保留，不纳入缓存清理；一次性带签名下载 URL／DNS／路由探测 JSON 已精确删除。

用户提供的九来源样本均已真实成功。当前照片多为账号自分享或匿名分享，其他分享者、长期凭据更新、风控／验证码与限流情形没有全部真实覆盖；对应协议和错误处理已有合成回归。天翼本轮真实目标回执重启恢复已覆盖，当时其他真实取消、OSS 分片重启与通知恢复尚未覆盖；后续真实 TG 阶段补验见末节。OSS completion 未额外制造远端未知写入，相关回执保护仍由项目入口集成和内存／SQLite 竞争测试覆盖。

对于mkdir／save／OSS completion回执丢失且无可核验ID的任务，结果明确保持unknown，禁止自动重发或按同名猜成功；需要人工只读确认或可靠ID证据后恢复。认证刷新冲突或清理失败保留任务／资源checkpoint和脱敏错误，不报告假成功。

自动化测试 SQLite／spool 使用 pytest tmp_path；真实验收状态单独保留。仓库缓存及验证用 node_modules 链接／frontend 构建产物清理；源码与可审查文档保留，未 merge、push 或删除旧工作树。

## 本批修复验证快照

- 首批修复快照：Rapid 联合 `1318 passed`，入口补验 `272 passed`，共 `1590 passed`。
- 最终剩余四来源修复及补验：Rapid 单元、九来源集成与四项合同联合 `1351 passed`，23.05 秒；Telegram／runtime／admin 入口 `272 passed`，2.34 秒。两组无重叠，共 `1623 passed`。
- 全仓 Ruff lint 与格式检查通过，`2484 files already formatted`；modularity、分层 baseline 与 diff 检查通过。
- 本批独立只读审查及相关 86 项定向测试通过；追加复核 19 项通过，确认 UC 旧租约回归、SQLite 恢复与匿名入口测试缺口已消除，范围内没有剩余已证实阻断。前端没有本批新行为改动，沿用前轮完整前端隔离验证快照。

核心联合验证命令：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q -o addopts='' tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py tests/contract/test_netdisk_rapid_115_contract.py tests/contract/test_netdisk_rapid_admin_api_contract.py tests/contract/test_netdisk_rapid_api_create_contract.py tests/contract/test_netdisk_rapid_e2e_contract.py --tb=short
```

入口补验命令：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q -o addopts='' tests/unit/test_tg_rapid_callbacks_config.py tests/unit/test_tg_rapid_feature_loading.py tests/unit/test_tg_rapid_picker_callbacks.py tests/unit/test_tg_rapid_picker_view.py tests/unit/test_tg_rapid_error_hints.py tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_tg_rapid_command_url_flow.py tests/unit/test_tg_rapid_pick_jobs.py tests/unit/test_runtime_netdisk_rapid_hot_reload.py tests/unit/test_admin_config_registry_roundtrip.py tests/unit/test_admin_config_usecases_pr4.py tests/unit/test_powerlist_contract_smoke.py --tb=short
```

## 最终审查

独立只读 reviewer 对 115 writer、executor、credential/secret CAS、任务重试、取消补偿与 owner 清理核对；所有已复现阻断问题均已 RED → GREEN。首批复核百度 token 边界、旋转材料、迅雷 cleanup scope 与密码竞争；剩余四来源复核匿名读取边界、官方身份、删除恢复与阿里 202 回收，指定 Rapid 范围没有剩余已证实阻断。真实验收边界见上节。

OpenAPI 直接由 FastAPI router 生成，未启动服务；只替换 Rapid paths及其schema，逐项断言其他 paths/schema 与基线相同。沿用前端dump的localeCompare排序再生成类型，生成结果可重复。

## 清理与交付状态

最终执行 `npm run clean` 与只读 `tools.check_tree_clean --mode transients`，均返回 `[OK] transients is clean`。已清理 `__pycache__`、Ruff／Mypy／Hypothesis缓存、frontend/dist及前端验证用node_modules符号链接；源码、设计／计划／验收文档和测试保留。在管理 API 验收阶段停止了已被新通过结果替代的三条遗留测试进程，当时未停止项目服务或其他工作树进程。后续生产停启与开发实例清理见末节。

`git diff --check` 与 `git diff --cached --check` 均通过。三个新文档因已有docs忽略规则以精确白名单纳入索引，未改变ignore规则；本轮源码、测试与接口产物统一暂存供完整diff审查。原主仓库仍为同一HEAD及原未跟踪 `tests/unit/tools/test_netdisk_credentials_tool.py`，没有覆盖用户改动。独立工作树尚未commit／merge／push。

## 前端隔离补验

完整前端门禁的依赖缺口已闭环：临时目录只复制已提交package／pnpm-workspace／lockfile及patches，没有修改主仓库node_modules；使用短期npm-exec的pnpm按锁安装，跳过仓库生命周期脚本和Git hooks。`vitest run --coverage`、全仓前端`eslint . --max-warnings 0`、`vue-tsc --noEmit`、Vite production build和重生成API类型字节比对均通过。临时安装目录、依赖链接和生成类型比较文件已清理；coverage／dist通过项目clean命令清理。

## 真实 Telegram 开发验收（2026-10-25 至 26）

用户明确授权使用现有生产 Telegram／115 凭据，并暂停生产进行真实私聊验收。生产容器 `subnotifyhub` 于 2026-10-25 21:36（UTC+8）正常停止；隔离开发实例使用 `create_app()`、APP_ROLE=all、真实 polling／dispatcher／Rapid runtime，在 `127.0.0.1:18011` 运行单 worker。凭据、Rapid DB、TG offset／callback DB、缓存与证据位于独立 `telegram-dev` 目录，不导入生产数据库。无关采集和通知关闭，所有测试只在用户授权的机器人私聊进行。CUA 未接入 Telegram，发消息、勾选、整目录确认、取消和重试由用户实际操作，未模拟 update。

本阶段同样保持 OpenList 配置为空，脱敏请求记录的 OpenList 调用为 **0**。九来源均从真实 TG 入口执行，结果如下。首轮部分来源在修复前漏终态通知，不能把首轮记作所有通知均正常；后续单文件、百度重试、天翼、普通上传、目录和重启恢复有真实通知回执。

| 来源 | 开发 TG 任务 ID | 最终结果 |
| --- | --- | --- |
| 夸克 | `netdisk-rapid-edfec45cffcc466ca5d87c94fbe0a4b7` | success／target_hash_rapid |
| 百度 | `netdisk-rapid-78fa61fb9b9a4bb7bfdc4e74bf2e8f2f` | 真实 TG 重试后 success／target_hash_rapid |
| 123 | `netdisk-rapid-a0d6e8832123491db71fe162a886c086` | success／target_hash_rapid |
| 迅雷 | `netdisk-rapid-943cfb72ef6944ab94af726d5fa87692` | success／target_hash_rapid |
| 光鸭 | `netdisk-rapid-71623c42ff3a434886b4e8c0ac65cf1e` | success／target_hash_rapid |
| 阿里 | `netdisk-rapid-938e85b259af49d9af00ea5f464ffccd` | success／target_hash_rapid |
| UC | `netdisk-rapid-5e0c1220d7d44048989e772dda624a40` | success／target_hash_rapid |
| PikPak | `netdisk-rapid-fd1ff75a151f411f9e883e38fb952e0a` | success／target_hash_rapid |
| 天翼 | `netdisk-rapid-7f399a3d5c1f4d62a6880a5097d54878` | success／target_hash_rapid |

九任务复用照片目标 `3547621225717040192`。在本轮结束时再次查询 115，名称、大小、SHA1 与 `test` CID `3547616818325620298` 正确。

### 实测修复与 RED → GREEN

| 实测问题 | RED／最小修复 | 回归 |
| --- | --- | --- |
| 19 位 `dir=<cid>` 被忽略；picker 与目录预览丢单次目标 | 扩展 CID 解析，目标保留到提交 | TG command／picker／submit tests |
| 天翼中文括号访问码混入 URL | Rapid handler 使用清理后的 URL 与密码 | TG command flow |
| 单文件探测后部分来源创建 batch，显示任务 `-` 并漏通知 | 将已探测 entry_ref 交同一 facade.submit_selection，要求单任务回执 | TG submit／command tests |
| 百度官方 dlink 新路径 `/file/...` 被拒绝 | 依据固定 PowerList `linkOfficial` 与真实响应允许官方路径，账号 token 仍只附官方 HEAD | test_python_baidu_official.py |
| 重启丢通知；旧 run、bot 切换或 ReadTimeout 造成错发／重发 | 先持久上下文；bot／chat 校验；pending→sending→delivered CAS；无回执 unknown；底层单物理请求 | notification_recovery／send_once tests |
| 自动恢复增加 run_no，被误判旧通知 | run 变更与 task_automatic_resume origin 原子提交，逐代迁移未发通知；人工 retry 的 crash 窗口不继承旧通知 | 真实 SQLite 两次恢复、retry commit-before-attempt、resume commit-before-attempt 回归 |
| 停机中断哈希提前清理副本，重启 NOT_OWNED | cloud189／aliyun 默认入口复现资源 done；CancelledError 保留副本，用户取消仍清理 | fake_server shutdown_during_hashing：2 RED→GREEN；相关 9 passed |
| 目录递归把目录计入 skipped，预览与结果数量不同 | generic／Quark／UC 递归仍遍历目录，仅输出文件 | native_recursive_file_count：3 passed |
| 阿里快速预览后展开 HTTP 429 | 固定 PowerList aliyundrive_share/limiter.go List 3.9 rps／burst 1；共享 Python client 列表节流，仅同页只读 429 等待 2／4 秒最多三次 | 并发间距、同 marker 重试、持续限流有界、下载不重放 |
| 展开失败无子任务，TG 仅显示共0／失败0 | 汇总显示明确错误与重新提交提示，纯格式函数移入 formatting.py | batch_expansion_failure_without_children |
| 115 正常 7/701 加密响应在 SDK LZ4 解析越界 | 实际 HTTP200／密文220 B，AES 解密208 B，最后 LZ4 帧余单零字节；局部 parser 沿用 SDK AES／LZ4，校验帧及零填充；instance upload_init 绑定默认 parser，SDK 签名／加密／proof 序列保留 | 真实 P115Client 无网络 request：3 RED→GREEN，含普通初始化回调；HTTP401／429／502接缝另3 RED→GREEN |

独立 reviewer 已复核通知 origin 原子性、人工重试隔离、CancelledError 清理分支、列表限流与 SDK parser／HTTP 错误接缝，已证实的 P2 均补回归修复。新 parser 使用明确异常类型，未扩大 broad-exception baseline。

### 真实普通上传、取消、目录与恢复

- 普通上传：阿里随机测试文件经 TG 勾选后，任务 `netdisk-rapid-286d06315c6e4858a260d70728057b14` success／target_native_upload；TG message 3125 明确“普通上传”。目标 `3547792487705740721`，1,048,833 B，SHA1 `98A8C7BC7C7D8E961E5BCA45F48231F1E10F0D39`，来源完整读取一次，正确保存到 19 位 CID。
- 取消：用户实际取消 `netdisk-rapid-7935187cb78046558c5cc0954311b7b1` 的 run 2，真实 cancel callback 与 message 3138 对应。任务 cancelled，目标写入前停止，缓存清空，来源受管副本清理，原件保留。先前已成功交付的另一个取消测试文件 `3547796524077418483` 保留。
- OSS 分片重启：任务 `netdisk-rapid-fa56f41d5b364e7590a097bca8dcf783` 在首个真实 10,485,760 B 分片 PUT 完成后暂停；完整缓存为 16,777,473 B，upload_id 已落库。正常停开发再启动，沿用 upload_id hash `b82c4f77d8cfdfbc`，列远端 parts 后完成剩余 6,291,713 B，来源下载／重新保存为0，最终 success／target_native_upload。目标 `3547805577834923938`，SHA1 `B2858D462D7D404738127C38D3F2431A90B5B226`。这次在修复前漏通知，随后用单文件恢复专门补验，未改历史证据。
- 目录：批次 `netdisk-rapid-batch-2d48fb7c13f342b7b9f4d666a9739183` 实际预览2文件，第二项在真实目标回执落库／元数据验证后暂停再重启。最终2个子任务均哈希秒传成功，TG message 3159“共 2 · 成功 2 · 失败 0”，汇总发送1次，未增加第三个目录 skipped item。
- 单文件通知恢复：`netdisk-rapid-4b5c426876504976a4c46047fe491db1` 原 run1 为 SDK 越界失败，message3160如实记录。用户 TG 重试到 run2，只读 preid131072 B和服务器范围132323 B，真实7/701与目标元数据核验通过。在 pending 通知检查点正常停机；启动自动恢复到 run3，只核验已保存目标，不再下载／保存／上传。旧失败回执保持 delivered，run2 pending→superseded，run3 message3164一次“哈希秒传”。当前受管资源 done。

阿里测试目录在同账号资源盘，三个随机 `.txt` 原件全部核验名称、大小、SHA1、parent ID并保留；官方分享页面隐藏裸 `.bin`，调整文件扩展名后可见，内容未变。最初目录建在旧默认盘后已按同owner证据迁移到用户可见资源盘。另准备的123测试原件保留，未计入阿里验收。

历史失败保持可读：首次目录批次 `netdisk-rapid-batch-e34f6355667344b385039ed870991196` 为 partial_success（限流项与旧目录skip）；限流补验批次 `netdisk-rapid-batch-65285815e2b444a29d378149fa6199c2` 展开HTTP429而失败；重复天翼任务 `netdisk-rapid-5002b07089484d599f3ec7505a2d86e7` 停机清理副本后失败。修复后的对应路径有通过证据，未把这些历史改成成功。一次用户复制的阿里 URL 在 `/s/` 后含真实换行，空分享 ID返回404；完整单行重发后正常，未加入猜测拼接。

### 最终状态与边界

验收目录 `telegram-dev` 保留脱敏 wire-evidence.jsonl、独立DB／密钥和 `tg-final-acceptance.json`。最终4份115交付元数据再核验通过，3份阿里原件保留，12条阿里受管副本／目录远端回收核验通过。16条来源资源记录中15条当前 done，1条已清理旧生命周期 archive 为 skipped；其副本与目录也远端确认回收。无活跃任务，spool 文件0。

开发已停止，临时 `.env`、带账号加密诊断响应、过期登录二维码与一次性登录材料精确删除；独立加密凭据／恢复DB／原随机文件／115交付保留。检查临时Surge规则为空，生产和项目持久代理配置未修改。

生产于 2026-10-26 01:43:52（UTC+8）恢复原容器，healthy，`8001/readyz`=200，TG polling startup已记录，无getUpdates409冲突；开发18011不可达。没有导入开发offset或数据库，没有合并／部署新代码。

真实暂停点仅包裹原 SDK／业务调用，在真实分片PUT或目标核验完成后等待，不替换响应或成功判断。未知 mkdir/save/OSS completion回执没有在真实账号额外制造；此类不自动重发由合成集成／SQLite回归验证。样本仍以自分享和匿名分享为主，长期风控、其他分享者和凭据轮换的真实覆盖有限。历史自动恢复没有origin标志时不回填或重发通知；发送结果unknown仍需从任务列表查询。

最新验证使用 Python3.12，相关Rapid／九来源集成／四合同／TG／runtime／admin／adapter联合1695 passed（29.35秒）；最后异常捕获收敛后 parser与broad-exception合同联合27 passed，最终联合包含该合同共 **1712 passed（31.40秒）**。全仓Ruff、格式2490文件、layering、局部modularity通过，`npm run clean` 和diff检查通过。前端本阶段无行为修改，沿用前述完整隔离前端验证。主仓库仍保持原HEAD与原未跟踪凭据工具测试；本轮工作全部留在独立工作树，未commit／merge／push。

## 正式发布准备（2026-10-26）

实现提交为 `07cb8b2d`；首次 pre-commit 复杂度门禁发现六个超标函数，先取得 238 项行为基线，再局部提取 handler／租约／删除恢复步骤，238 项通过且所有实际 hooks 通过，未降低阈值或添加 noqa。独立只读 reviewer 追加检查 150 项单元和 53 项集成通过，无已证实阻断。随后以 `f3d14aab` 合并最新 `origin/main`（`83e8b071`，PR #276），无文件冲突。

合并后 Rapid／TG／runtime／admin／合同和最新 Rex 特别篇解析联合 **2010 passed（39.57 秒）**；后端全仓 Ruff／format、compile、ban-patterns、modularity 和静默异常门禁通过。Pyright phase1 零错误，phase2 444 项既有 baseline、`added=[]`。OpenAPI 重生成字节比对通过。

前端发布审计复现 GHSA-587h-7wmj-h5pm：Vite <=6.4.3 high，`pnpm audit --audit-level high` 退出 1。最小修补升级至 Vite 6.4.5，保留所有既有传递依赖版本及审计例外；按 exact lock 在隔离 `frontend-build` 执行 frozen 安装成功。补丁后审计退出 0（1 low、4 moderate，无 high／critical），98 文件 **856 passed**，coverage 达标（Statements 77.33%、Branches 68.17%、Functions 79.88%、Lines 78.87%），全 lint、vue-tsc 与 production build 通过。补丁前 Playwright **64 passed**；补丁后的最终 e2e 随正常 pre-push 门禁执行。版本 2.0.6 一致性测试先 RED 两项，再 GREEN 两项。

用户要求使用功能分支 → PR → CI → 合并 main → 现有手动 `Release / Docker Image` → 正式镜像上线。发布准备未绕过 Git hooks、PR CI 或本机构建替代发布；未修改镜像 target、平台、CI 门禁和 Compose 默认姿势。生产仍运行旧镜像，已保留回滚 tag。仅来源凭据计划迁入生产；开发任务、TG offset 和恢复数据库继续隔离。后续正式 PR、workflow、镜像 digest、备份与生产复核证据保留于 `/Users/dala/.codex/rapid-verification/SubNotifyHub-20261025/release-20261026`，不把凭据写入仓库。

## 2.0.6 正式发布与锁定环境补验

以上发布准备为历史阶段。PR [#277](https://github.com/zxc-1/SubNotifyHub/pull/277) 已以 `bcb798dc9041adccde95cd630ba6d993c31b5f6b` 合并；PR CI、主分支 CI 和 [Release run 40221059503](https://github.com/zxc-1/SubNotifyHub/actions/runs/40221059503) 均成功，主分支测试 10841 passed、6 skipped。正式 2.0.6 镜像按原 Compose 上线，完整卷备份恢复检查通过，只导入八来源凭据，原 39 条历史记录保留。

生产 TG 新任务 `netdisk-rapid-ff0c8e05b59e4152bbba264d5198ac32` 暴露 115 初始化 HTTP 405；迅雷读取另暴露失效 refresh token。用户要求集中验证修复后再统一发布，因此后续补丁留在 `codex/rapid-runtime-verification-20261026`，没有在各单项修复后立即发布。

### 补丁与失败复现

- 正式锁定依赖为 `p115client==0.0.9.0.2`、`p115oss==0.1.0.2`、`p115cipher==0.0.5.2`。本地验收环境曾为较新 SDK，原锁定 SDK 会覆盖传入参数，固定发送 `appversion=99.99.99.99` 与同版本 User-Agent。真实同内容请求中该版本返回 HTTP 405；`36.2.28` 返回 HTTP 200、正常 7/701 范围证明。
- 在原正式镜像挂只读工作树运行 SDK 接缝回归，三项版本断言 RED。最小修复在现有实例适配层构造初始化表单与版本头，仍用 `p115cipher.make_upload_payload` 签名和加密、原 SDK request 及 `upload_file_init` 范围回调，保留 LZ4 尾零解析。测试同时解密请求检查版本、目标、preid、范围签名和入参未被改写。临时 SDK 升级及其传递依赖改动已撤回。
- 迅雷刷新 HTTP 400 `invalid_grant` 经原始响应解析为 `NATIVE_AUTH_REQUIRED`，在分享请求及凭据缓存写入前停止；HTTP 200/400 两种拒绝均覆盖。
- 光鸭旧 access token 到期，官方身份接口返回 HTTP 401，原逻辑显示为 `ACCOUNT_PRINCIPAL_MISMATCH`。回归先 RED，再保留 `NATIVE_AUTH_REQUIRED` 原错误；身份校验仍先于来源复制。相关 58 项通过。光鸭仍按既有手工 access credential 合同使用，过期时需要重新配置；本轮未扩张其自动刷新合同。
- 迅雷沿用既有 Browser 登录流程重新授权，官方 `/v1/user/me` 确认原账号。光鸭用原 refresh grant 获取新材料，官方身份与原已保存 token subject 一致；新材料只进入隔离开发库，待开发停止后按来源凭据范围同步。

### 本轮真实 TG 与 115 复核

开发运行原正式 `dala666x/emby_notifier:2.0.6` 镜像，只读挂载补丁工作树，使用镜像内原锁定生产依赖。独立 Rapid DB、TG DB 和 offset 位于 `release-20261026/locked-runtime-dev/runtime-dev`；开发没有挂载生产数据卷，OpenList 配置为空。桌面 Telegram 实际发送用户提供的九来源分享及新随机文件，真实 polling／dispatcher／runtime 处理，未构造模拟 update。

九来源各一次成功哈希秒传并收到终态通知；光鸭首次认证过期的失败记录保留，刷新后新任务成功。新的阿里单文件分享包含 1,048,833 B 随机内容，任务 `netdisk-rapid-ba3135013b634595ac9faf3ff9c94d9e` 经 TG 自动提交后真实 `success / target_native_upload`，消息 3202 明确显示“普通上传”。115 目标 `3547914232227955952`，名称 `tg-locked-sdk-82802bae.txt`，SHA1 `5690D5FA17AC1C2F7D68BE7C7DE86B097CFBF267`，父目录为 test CID `3547616818325620298`。

十份成功交付逐项重新只读查询 115，文件 ID、名称、大小、SHA1 和父目录全部匹配；真实成功通知 10 次，11 条通知状态均 delivered（含原失败通知），TG polling 409 为0、OpenList调用0、spool文件0。五份实际来源副本记录均 done；首次光鸭认证失败前的无 file_id、无远端写入 prepared 记录保留作审计，不改写历史。

最终相关回归在正式镜像锁定依赖上 **1417 passed（34.26 秒）**，包含 Rapid 单元、九来源 fake-server 集成、115／入口／管理台／退役合同、TG 提交与通知恢复、runtime 热更新和版本一致性。独立 reviewer 只读检查本轮十个文件及直接调用链，无已证实阻断；其本地新 SDK 回归只作为补充。生产依赖未新增或升级。详细脱敏证据为隔离目录中的 `locked-runtime-acceptance.json` 与 `wire-evidence.jsonl`。
