# `.env` 里的账号密码加密保存（PR E）

第六轮「待用户决定」第 2 项（`2026-10-26-config-panels-redesign-design.md` 第六轮）：HDHive 等明文凭据迁进加密存储。用户选了按建议做。实施步骤和剩余风险见 `docs/superpowers/plans/2026-10-30-env-credentials-encryption.md`。

第一版（8faaaa5d，PR #300）只加密账号密码；后续 f8e14814 把范围扩到 Token、Cookie、API Key，并补了单独挂载、密钥位置、容器环境变量等边界情况，ee452c75 让配置页提示解不开的密钥。下面按现在的代码写。

## 现状

- HDHive 账号密码以 JSON 明文存在 `/data/.env` 的 `HDHIVE_ACCOUNTS`；MediaHelp 登录密码 `MEDIAHELP_LOGIN_PASSWORD`、CD2 密码 `CRAWLER_DELIVER_CD2_PASSWORD` 也是明文。
- 读取方都走 `get_settings()`（签到、TG 解锁、Forward/Rex 登录、CD2 投递），没有直接读 `.env` 的。
- 配置页保存经 `save_unified_config` → `core/storage/env_store.update_env_file` 写 `.env`；「密码留空沿用旧密码」从 `.env` 原文快照里取旧值。
- `/debug/config`（`DEBUG_ENABLE_DEBUG_API` 打开时可访问，不鉴权）按键名里有没有 TOKEN、PASSWORD 等判断要不要遮挡，`HDHIVE_ACCOUNTS` 不命中，会原样返回带明文密码的 JSON。
- 仓库已有 AES-GCM 实现（`integrations/netdisk_connections/crypto.py`），生产上只有 Rapid 用，密钥在 `/data/netdisk_rapid/.rapid_credentials_key`。

## 范围

加密的键（`core/env_secrets.SEALED_ENV_KEYS`，共 17 项）：

- 账号密码：`HDHIVE_ACCOUNTS`（整段 JSON 一起加密，用户名也不留明文）、`HDHIVE_PASSWORD`（旧字段，代码里不再读，老的 `.env` 里可能还留着）、`MEDIAHELP_LOGIN_PASSWORD`、`CRAWLER_DELIVER_CD2_PASSWORD`。
- Token / Cookie / API Key / 密钥：`MEDIAHELP_TOKEN`、`CRAWLER_DELIVER_CD2_TOKEN`、`CRAWLER_DELIVER_CD2_WEBHOOK_SECRET`、`EMBY_API_KEY`、`TMDB_API_KEY`、`WEBHOOK_SECRET`、`METRICS_TOKEN`、`TG_BOT_TOKEN`、`TG_BOT_WEBHOOK_SECRET`、`CLOUD115_COOKIE`、`CLOUD115_OPEN_ACCESS_TOKEN`、`CLOUD115_OPEN_REFRESH_TOKEN`、`FORWARD_BRIDGE_TOKEN`。

第一版只做账号密码（能直接登录、常被多处复用，泄露后本服务没法替用户作废）。Token、Cookie、API Key 虽然能在源头吊销，泄露了照样能直接操作 MediaHelp、CD2、115 和 TG 机器人，所以后来也加上了。

- 配置页以外的写入方（`forward_bridge/auth.py` 刷新 MediaHelp Token、TG 扫码写 115 Cookie）都经过 `update_env_file`，写入时一样加密。
- `services/crawler/delivery_availability.py` 直接读 `.env` 判断 115 Cookie 在不在：解不开的按没配置处理，和 Settings 一致。

以后要加键：读取方都走 `get_settings()`（或像上面那样读 `.env` 后先解密），把键名加进 `SEALED_ENV_KEYS`。

## 设计

### 格式

就地加密，密文仍放在 `.env` 原来的键上：`KEY=enc:v1:<key_id>:<base64url(nonce‖ciphertext‖tag)>`。

- AES-256-GCM，每次随机 12 字节 nonce。
- AAD 是 `subnotifyhub-env-secret-v1\0<键名>`：密文挪到别的键上解不开。
- 密文只含 `[A-Za-z0-9_:-]`，`.env` 编码不会加引号。

### 密钥

- 和 `.env` 同目录的 `.env.key`（`ENV_PATH` 改过就跟着走，`<文件名>.key`），JSON `{"version":1,"key_id":…,"key":<base64>}`，0600。
- 设了 `ENV_SECRETS_KEY_FILE` 就用它指定的位置：想把密钥放在另一个持久卷、和 `.env` 分开备份时用。
- 写法：临时文件 → fsync → `os.replace` → 目录 fsync。`key_id` 取密钥 SHA-256 的前 16 位十六进制。
- 跟 `.env` 放一起：Docker 卷 `/data` 整体持久化，备份时自然一起带走；`.gitignore`、`.dockerignore` 的 `.env*` 也盖住它。
- 不复用 Rapid 或 m5 的密钥文件：
  - Rapid「已有密文就不重新生成密钥」只认它自己的表，盖不住 `.env`。
  - m5 的 `rotate-key` 换完 `connections.db` 就删旧密钥，`.env` 里的密文会解不开。
- 分层规则不允许 `core` 引用 `integrations`，所以在 `core/env_secrets.py` 里单独写这一小段，用同一个 pycryptodome（已在依赖里）。

### 写入

`core/storage/env_store.update_env_file` 在文件锁里、读完当前内容之后加密：

- 范围内的明文换成密文；已经是密文的原样写（回滚旧密文时字节不变）；空值不加密。
- 第一次真要加密时才建密钥文件。
- 新增参数 `seal_secrets=True`，只有解密工具传 `False`。
- 密钥丢了或损坏、而写完之后 `.env` 里仍有别的密文依赖它：拒绝写入，不悄悄换新密钥让那些密文作废。
  - 配置页保存传 `raise_secret_errors=True`，拿到带键名的错误并显示原因。
  - 后台写入方（MediaHelp 刷新 Token、扫码写 Cookie）拿到 `False` 和一条警告，不被异常打断。
- 这次改动把所有现存密文都换掉了，才建新密钥。
- 容器 `environment:` 里还有密文（`seal-value` 生成的）时，同样不换新密钥：它们也靠现有密钥解开。
- `.env` 被单独挂载成一个文件（和所在目录不在同一个文件系统）时不加密、按明文写，并记一条警告：旁边的密钥文件在容器重建后会丢，之后密文就解不开了。设了 `ENV_SECRETS_KEY_FILE` 时按指定位置放，不做这个判断。

配置页保存、导入、回滚、cd2 迁移都经过这里，不用各自记得加密。`.env.local` 迁移直接调 `dump_env_file`，它带进来的明文由紧接着的启动迁移加密。

### 读取

`Settings` 的 `model_validator(mode="before")` 解密，所有读取方照旧用 `get_settings()`，拿到的是明文。

- 解不开（密钥丢了、损坏、对不上、密文被改）时，这一项按「没配置」处理，回到默认值。
- 每个键记一次警告，写原因、密钥路径和处理办法。
- 不抛异常，不挡启动。
- 配置页 GET 返回 `unreadable_secrets`（只有键名和原因），页面顶部提示哪些值解不开、怎么处理。

### 配置页保存

`_load_old_env_snapshot` 读出 `.env` 后先解密：

- 「留空沿用旧密码」、变更判断、脱敏值跳过都按明文比较。
- 解不开的保持密文，回滚时原样写回。

### 存量迁移

启动迁移 `seal_plaintext_env_secrets()` 把 `.env` 里范围内的明文就地换成密文。

- 顺序：在 `.env.local` 迁移和 cd2 迁移之后、重建 Settings 之前。
- 没有明文时什么都不做，也不建密钥文件。
- 失败只记警告：明文照样能读。
- 这些迁移跑在 `init_logging` 之前，INFO 会被丢掉：结果放进 `StartupEnvReport`，`create_app` 在日志就绪后再记「已把 .env 里 N 项密钥改为加密保存」。
- `.env.local` 里已经迁进 `.env`（且 `.env` 里能读出来）的密钥类明文会从 `.env.local` 删掉，免得明文副本留在密文旁边；其余键不动。

进程环境变量（容器 `environment:`）里的值不经过 `.env`，pydantic 也优先用它，所以不加密。

### `/debug/config`

范围内的键一律按敏感值遮挡。#297 起要管理后台会话才能访问；遮挡和配置页共用 `core.secret_mask.mask_fully`：已设置的显示 `****`，没设置的是空串，不露长度和首尾字符（fix/remaining-risks 里 rr-sec2 的 1697fe00）。

### 运维工具 `python -m tools.env_secrets`

- `status`：列出 `.env`、密钥文件路径和每个键的状态（已加密 / 明文待迁移 / 解不开及原因 / 未设置），不打印值。
- `decrypt [--apply]`：把密文写回明文，降级到旧镜像前用。有解不开的就拒绝。
- `drop-unreadable [--apply]`：删掉解不开的值，密钥真丢了时用，之后在配置页重新填。
- `decrypt` 和 `drop-unreadable` 在 `.env` 的锁里重新读、重新算再写（`transform_env_file`），不会覆盖期间配置页写入的值；写失败和读不了分开报。
- `seal-value <键名>`：从标准输入读明文，输出可以填进 compose `environment:` 的密文（靠现有密钥解开）。
- 默认只预览；`--apply`（和 `seal-value`）要求当前用户是 `.env` 的属主。容器里用 `docker exec -u appuser`，免得 root 写出应用读不了的文件。

### 不变的部分

- 配置导出「含密钥」仍是明文，可选口令加密。
- 导入走保存链路，写入时自动加密。
- 前端拿到的仍是脱敏值或账号摘要，不改前端。
- v1.5 的 `.env.local` 不动。

## 防住什么

- 防只拿到 `.env` 的情况：贴进聊天、单独备份、被别的容器单文件挂载、误提交。
- 防不住拿到整个 `/data` 卷的：密钥就在旁边。
- 防不住能在容器里执行代码的。
- 防不住能登录管理后台的：可以导出含密钥的配置。

## 升级与降级

- **升级**：启动时自动加密存量明文，日志记一条「已把 .env 里 N 项密钥改为加密保存」。建议升级前照常备份 `/data`。
- **降级到旧镜像**：先在新镜像里执行 `docker exec -u appuser subnotifyhub python -m tools.env_secrets decrypt --apply`，再换镜像。
  - 不做的话，旧镜像把密文当明文用：TG 机器人、Emby、HDHive 签到、MediaHelp、CD2、115 都会失败。
  - 换回新镜像即恢复。
- **迁移或备份**：`.env` 和 `.env.key`（或 `ENV_SECRETS_KEY_FILE` 指定的文件）要一起带走。只单独挂载 `.env` 文件的部署不会加密（见「写入」），想加密就改成挂载目录，或用 `ENV_SECRETS_KEY_FILE` 把密钥放到持久位置。
