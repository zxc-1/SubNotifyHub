# `.env` 账号密码加密（PR E）实施

设计见 `docs/superpowers/specs/2026-10-30-env-credentials-encryption-design.md`。分支 `fix/encrypt-env-credentials`，叠在 `fix/reliability-followups`（#298）上。

## 步骤

- [x] RED：加解密与写入（`tests/unit/test_env_secrets.py`）——密文格式、AAD 绑定键名、篡改、密钥丢失/损坏时拒绝写入、回滚旧密文字节不变、`seal_secrets=False`、启动迁移和启动顺序
- [x] RED：读取与配置页（`tests/unit/test_env_secrets_settings_and_admin.py`）——Settings 解密、解不开回默认值、留空沿用旧密码、同值不算变更、回滚后仍能解密、导入写密文、导出含密钥给明文、`/debug/config` 遮挡
- [x] RED：运维工具（`tests/unit/tools/test_env_secrets_tool.py`）
- [x] 实现 `core/env_secrets.py`、`env_store.update_env_file` 加密
- [x] 实现 Settings 解密、配置页快照解密、启动迁移、`/debug/config` 遮挡
- [x] 实现 `tools/env_secrets.py`
- [x] 调整读 `.env` 原文断言明文的旧测试（改成解密后比较）
- [x] `npm run pr:gate`、推送、开 PR（base `fix/reliability-followups`，#300）

实现中补的一处：启动迁移跑在 `init_logging` 之前，那时记的 INFO 会被丢掉。改成迁移返回加密了的键，`create_app` 在日志初始化之后再记「已把 N 项账号密码改为加密保存」。

## 剩余风险

- 防护范围：密钥就在 `.env` 旁边，拿到整个 `/data` 卷、能在容器里执行代码、能登录管理后台（可导出含密钥的配置）的，照样拿得到明文。
- 降级前必须先 `decrypt --apply`。忘了的话旧镜像把密文当真值用，TG、Emby、HDHive、MediaHelp、CD2、115 都会失败；不丢数据，换回新镜像即恢复。
- 只单独挂载 `.env` 文件、没挂整个目录、也没设 `ENV_SECRETS_KEY_FILE` 的部署：不加密、按明文保存（启动时警告）。默认的 `docker-compose.yaml` 挂的是整个 `/data` 卷。
- 容器 `environment:` 传进来的明文不经过 `.env`，不加密（启动时提示可以用 `seal-value` 换成密文）。
- v1.5 的 `.env.local` 里，密钥类以外的键仍原样留着（Settings 不读它）。
- 配置页给 Token、API Key 打码仍是首尾各露 4 位（超过 8 位时；原有行为，只有管理员看得到）。账号密码（MediaHelp、CD2）#297 起整串遮挡。
- 没在真实容器里、对真实 HDHive、MediaHelp、CD2 登录验证过。验证手段是单测和进程内 `create_app()` 冒烟：存量明文被加密、Settings 读到明文、配置页 GET 不泄露明文和密文。

后续 commit 已处理、从上面删掉的：密钥丢了时配置页没有提示（ee452c75 加了「解不开的密钥」横幅）；`.env.local` 里重复的明文密钥（f8e14814 迁移后删掉）；Token、Cookie、API Key 仍是明文（f8e14814 加进范围）；`/debug/*` 不鉴权（396ec2a4 要求管理后台会话）；`decrypt --apply` 读写之间被覆盖（f8e14814 改成在锁里读写）；`.env.local` 迁移日志被丢（f8e14814 日志就绪后再记）；导出「含密钥」口令可以留空（#297 起必须设口令）；启动时加密失败的提示没写明哪些值仍是明文（cd728da2）。
