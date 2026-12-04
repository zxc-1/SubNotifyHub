# Telegram 实测问题修复与补验计划

**目标：** 修复场景 2、7 的真实失败，补场景 1、6 的自动化证据，诊断场景 4 的来源配置前置，提交 PR 并回填 `/tmp/snh-codex/report.md`。用户明确排除场景 5（HDHive）。

**范围：** 使用 `fix/tg-validation-followups`，基于现有叠栈 PR #323 的 `fa156bd3`；不改生产配置、数据库 schema 和默认部署。按用户追加授权，只读本机生产夸克来源凭据，在本机内存解密并用验证实例密钥重新加密保存；凭据不进入代码、报告或 PR。真实 Telegram 操作只限 DevelopTest_bot 私聊；18041 仅通过既有 restart18041.sh 重启。来源账号复制仅限用户授权的夸克配置。

**方案：** 复用已有 HTTP 链接预览确认与后台任务流程。只把明确 `.torrent` 路径的剩余链接送入该流程，普通网页继续原行为。Telegram SQLite 存储和同库持久缓存统一使用同一池配置，避免按路径缓存的池被不同配置反复关闭；目录偏好读取失败应终止提交并给出可重试提示。已存在的幂等保护不重写，用真实存储和回调集成测试补证明。

备选方案中，直接将全部 HTTP 当作自动离线会绕过确认；全局改连接池按配置分桶扩大所有调用者语义，均不采用。

## 任务 1：目录偏好可靠性

- 修改 `core/cache/persist_cache.py`：与 `tg_bot/storage/db.py` 使用同一 `PoolConfig` 参数（2/20，DB_CONNECT timeout），保持已有连接池热更新合同。
- 新增 `tests/unit/test_tg_shared_pool_lifecycle.py`：真实 tmp SQLite，依次在两个模块获取池，持有先前引用时仍可查询；不 mock get_sync_pool。
- 修改 `tg_bot/app/handlers_cloud115.py`：模式读取异常停止提交，返回明确的失败合同和中文提示；不得返回 False 触发直提。
- 同步检查 HTTP 预览提交和离线文件确认的相同读取路径，HTTP 读取失败保留可重试选择会话；文件确认读取失败给出终态失败回执，两条路径均不调用 115。
- 每个行为先跑新测试确认 RED，再最小修改并确认 GREEN。

## 任务 2：torrent 预览路由

- 修改 `tg_bot/app/router.py`：URL handlers 消费之后，剩余 URL 中路径后缀为 `.torrent`（允许 query/fragment）走 `handle_http_other_summary`，普通网页保持现有提示，不执行网络探测或自动提交。
- 新增 `tests/integration/test_tg_torrent_preview_route.py`：真实 parser/router/summary/session；fake Telegram 网络；验证五条全选、预览、确认、取消的可达性。覆盖普通网页、已消费 Rapid 分享、伪后缀 query 不误入。
- 定向测试 RED -> GREEN 后复跑 router、http_other 和后台取消现有测试。

## 任务 3：重复、晚到回调、非发起人

- 新增 `tests/integration/test_cloud115_dup_callback_lifecycle.py`：真实 SQLite、第三次重复卡、dedup、guard、模板、SessionManager；只 fake Telegram/115 外部边界。
- force 并发与结束后重放仅一次 SDK 提交；skip 后旧 force 不提交；其他 user/chat 不消耗原 owner 会话；复制会话到期只提示。
- 既有正确行为只补覆盖并复验，不为造 RED 修改生产代码。

## 任务 4：秒传前置与交付

- 按用户追加授权读取本机生产夸克配置，只复制到验证实例并重新加密，不落盘明文、不输出密钥值。
- 对分享失败核对上游 HTTP 状态、业务码和脱敏错误说明，不将内部映射码直接当作上游原因。
- 细化 NATIVE_ACCOUNT_UNAVAILABLE 的提示。现场确认两个分享均返回 HTTP 404、code 41011、分享地址已失效；让明确 404 优先于复用的密码错误码，保留非 404 密码错误合同。行为改变先补 RED。
- 定向 pytest -> ruff -> npm run clean -> 相关单元/集成/合同回归 -> git diff --check。
- 对通过验证的修复发布 PR（base `fix/rr-deadletter-delivery`），记录依赖 #323、测试结果与未解决前置；PR URL 和真实/自动化覆盖分别回填报告。

## 验证命令

在本工作树执行：

`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_shared_pool_lifecycle.py tests/integration/test_tg_torrent_preview_route.py tests/integration/test_cloud115_dup_callback_lifecycle.py`

`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache <changed-python-files>`

`npm run clean`

## 交付验证

- 最终相关单元、集成、日志合同测试：322 passed。Ruff check/format、分层检查、严格热点检查、git diff --check 通过，npm run clean 通过。
- 独立审查发现 malformed URL 阻断整条消息、文件失败回执编辑不确定时停留处理中两项问题，均以 RED → GREEN 修复并复核关闭。Quark 404 映射修复另经独立审查。
- 实机：场景 7 进入目录选择、取消后回执稳定且开关恢复；场景 2 汇总、五项预览和提交成功，后台约 3 秒结束，未赶上真人取消窗口；取消前零 SDK 提交、结束后回调保持回执由真实存储集成测试覆盖。
- 实机：Quark 来源账号前置恢复，两个分享实际上已失效；修正后机器人显示 QUARK_SHARE_EXPIRED。未创建秒传任务。场景 1/6 的晚到和非 owner 验证为自动化，未冒充真人第二账号实测。
- 完整本机证据与副作用保存在用户指定 /tmp/snh-codex/report.md；不将私人账号标识、凭据或个人截图上传 PR。
