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
- [ ] `npm run pr:gate`、推送、开 PR（base `fix/reliability-followups`）

实现中补的一处：启动迁移跑在 `init_logging` 之前，那时记的 INFO 会被丢掉。改成迁移返回加密了的键，`create_app` 在日志初始化之后再记「已把 N 项账号密码改为加密保存」。

## 剩余风险

- 防护范围：密钥就在 `.env` 旁边，拿到整个 `/data` 卷、能在容器里执行代码、能登录管理后台（可导出含密钥的配置）的，照样拿得到明文。
- 降级前必须先 `decrypt --apply`。忘了的话旧镜像把密文当密码用，HDHive、MediaHelp、CD2 登录失败；不丢数据，换回新镜像即恢复。
- 只单独挂载 `.env` 文件、没挂整个目录的部署，重建容器会丢 `.env.key`，这些值就解不开了。默认的 `docker-compose.yaml` 挂的是整个 `/data` 卷。
- 密钥丢了时，配置页的 HDHive 账号列表是空的，MediaHelp、CD2 密码也是空的，只有后端日志里有警告，页面上没有提示。
- v1.5 的 `.env.local` 不动：里面要是有明文密码，会一直留着（Settings 不读它）。
- 容器 `environment:` 传进来的值不经过 `.env`，不加密。
- Token、Cookie、API Key 仍是明文（不在这次范围）。
- 配置导出「含密钥」时口令可以留空，留空就是明文文件（原有行为）。
- 配置页给密码打码仍是首尾各露 4 位（超过 8 位时；原有行为，只有管理员看得到）。
- `/debug/*` 仍只靠 `DEBUG_ENABLE_DEBUG_API` 开关、不鉴权（原有）；这次只是让它把这些键遮住。
- `decrypt --apply` 先读、解密，再加锁写回：这中间如果配置页正好改了同一个键，会被工具覆盖。运维手动执行，概率很低。
- 同样在 `init_logging` 之前记的 `.env.local` 迁移成功日志也会被丢掉（原有问题，没改）。
- 没在真实容器里、对真实 HDHive、MediaHelp、CD2 登录验证过。验证手段是单测和进程内 `create_app()` 冒烟：存量明文被加密、Settings 读到明文、配置页 GET 不泄露明文和密文。
