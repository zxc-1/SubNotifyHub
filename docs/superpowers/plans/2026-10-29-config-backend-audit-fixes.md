# 配置页后端遗留问题修复（2026-10-29）

来源：`docs/superpowers/specs/2026-10-26-config-panels-redesign-design.md`「后续事项」。2026-10-29 按合并了 main（`eeaa5c72`）之后的代码逐条重新核实，全部属实，部分比原描述更严重。每条都按 RED → GREEN 修；只做不改变已部署用户行为的修法，改鉴权默认值、密钥存储方式的放到「待用户决定」。

测试命令（工作树没有自己的 .venv）：
`cd .worktrees/config-panels-redesign && PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. /Users/dala/Desktop/项目/SubNotifyHub/.venv/bin/python3.12 -m pytest <target>`（pytest.ini 已带 -q，不要再加 -q）。

## 分工（按文件划开，互不重叠）

| 组 | 负责 | 内容 |
|----|------|------|
| A | 子代理 cd2-tmdb | CD2 测试真正发 RPC（两种模式）；CloudAPI 登录移出事件循环 + 超时 + 校验 success；轮询先连接、失败整批退避；`/cd2/task` 状态守卫 + 通知幂等 + 无 Secret 时只当「立即轮询」信号；`/cd2/task` 的常量时间比较；TMDB `POST /test/tmdb` + 前端按钮；TG `/search` 缺 Key 提示；负缓存键带 Key 指纹 |
| B | 子代理 security | `compare_digest`（Emby / MediaHelp / TG / Forward）；TG webhook 日志里的 secret 改哈希；request_logging 的 route 标签移到 `call_next` 之后（`/metrics` 不再暴露 TG secret）；未授权私聊提示去掉白名单；HDHive 账号 JSON 解析失败的日志只记长度；Forward 登录在已配置 `MEDIAHELP_LOGIN_USERNAME` 时要求用户名一致 |
| C | 主线 | `restart_required` 与 default 按实际行为改正 + 删掉 runtime 的死集合 + 前端展示 `restart_required_keys`；Emby 横图回查解析失败不再空转 + `EMBY_WAIT_FOR_IMAGE_INTERVAL` 上配置页；HDHive 窗口 / Cron / mode 保存时校验、planner 无效 Cron 退避不退出、手动签到加锁；前端按接口单独设超时；通知器只在相关键变化时重建、复用注入的 TG caller、聚合 flush 失败重试并写死信、退出前 flush；删除不再使用的 FieldCheckbox / FieldList / FieldSegment |

## 待用户决定（不在本次修改范围）

1. Forward 没配 Token 时默认拒绝（现有没配 Token 的客户端会立刻 401）；登录限流。
2. HDHive 账号等明文凭据迁进加密存储（`integrations/netdisk_connections/crypto.py` 已有 AES-GCM，Rapid 在用）；存量迁移、旧镜像无法降级。
3. `/metrics` 加鉴权；TG webhook 改用 `secret_token` 请求头校验。
4. `/cd2/task` 没配 Secret 时直接 403。

## 进度

- [x] A 组（CD2 客户端缓存没做；无 Secret 时把回调只当「立即轮询」信号没做，因为轮询本身到不了终态，见设计文档第六轮「新发现」）
- [x] B 组
- [x] C 组；另外把 `HDHIVE_ACCOUNTS` 改为保存即生效（保存时清掉 TG 解锁的登录缓存），保存提示分成「重启后生效」和「下一轮排期生效」
- [x] 全量验证：`npm run pr:gate`、前端 vue-tsc / eslint / vitest / Playwright
