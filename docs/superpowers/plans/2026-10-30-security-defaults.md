# 安全默认值收紧（PR B）

用户在第六轮「待用户决定」里选了按建议做（`docs/superpowers/specs/2026-10-26-config-panels-redesign-design.md` 第六轮第 1、3 项），剩余风险也按建议处理。分支 `fix/security-defaults`，叠在 `fix/cd2-delivery`（PR #294）上。凭据加密（第 2 项）单独开 PR。

## 改什么

1. **Forward 没配 Token 默认拒绝**：`FORWARD_BRIDGE_ALLOW_NO_TOKEN` 未设置或为空时按「不允许」处理，只有显式 1/true/yes/on 才放行匿名访问。拒绝日志改成每个进程只记一次（客户端轮询会刷屏）。注册表和 `services/forward` 的默认值跟着改成 False；配置页在「没 Token、也没允许匿名」时说明 `/forward` 会全部 401。
2. **测试登录限流**（Forward 和 Rex 共用 `handle_login_access_token`）：
   - 按来源 IP（`core/webhook_security.get_remote_ip`，可信代理时取 XFF）计失败次数，10 分钟内 5 次失败就返回 429 + `Retry-After`，直到最早那次失败滑出窗口。登录成功清零。
   - 计入失败：MediaHelp 登录未通过、用户名和已配置的不一致（Forward 和 Rex 两处）。空字段（422）、没配 MediaHelp（503）不计。
   - 被锁时不请求 MediaHelp、不发通知。Rex 自己的用户名检查之前也先看锁，锁住时不论用户名对错都回 429，免得用状态码探出账号。
   - 「MediaHelp 登录失败」的 TG 通知全局 10 分钟最多一条，窗口内被压下的次数写进下一条。
   - 状态放进程内（单进程部署，见 `deploy-role-invariant-all-only`），重启清空。
3. **`/metrics` 鉴权**：新增 `METRICS_TOKEN`。四个 `/metrics*` 接口都要 `Authorization: Bearer <METRICS_TOKEN>`；没配置时一律 403（默认关闭）。Prometheus 用 `authorization.credentials` 配置。nightly 的 runtime baseline 把 401/403 也算「接口在」。
4. **TG webhook `secret_token`**：`setWebhook` 时带 `secret_token`，值为 `HMAC-SHA256(key=TG_BOT_TOKEN, msg=TG_BOT_WEBHOOK_SECRET)` 的 hex（64 位，符合 Telegram 的字符集和长度限制），不用新增配置；路径里的 secret 只出现在 URL，光拿到 URL 推不出请求头。入站时路径 secret 对上之后，再校验 `X-Telegram-Bot-Api-Secret-Token`，不一致返回 403。启动时和保存 `TG_BOT_*` 配置时都会重新 `setWebhook`，已部署的实例升级后自动带上。
5. **未授权私聊提示限频**：同一个 user_id 一小时内只回一次提示，最多记 1024 个用户（满了先清过期的，再不够就丢最早的）。
6. **Emby Webhook Secret 走请求头**：`verify_emby_webhook` 依次认 `X-Webhook-Token`、`Authorization: Bearer`、`?token=`。Emby 自带的 Webhook 设置只能填 URL（官方文档没提到自定义请求头，没在真实 Emby 上核实），所以 `?token=` 继续保留；前面有反向代理时可以由代理加请求头，URL 里就不用带 Secret。配置页 Webhook 面板加一句说明。

## 不改的

- 管理后台 `/admin/login` 的限流不在这次范围（没在待决定清单里），记为剩余风险。
- 阈值（5 次 / 10 分钟、通知 10 分钟、提示 1 小时）先写成常量，不加配置项。

## 步骤

- [x] Forward 默认拒绝：RED → 实现 → 面板提示
- [x] 登录限流 + 失败通知限频：RED → 实现（Forward、Rex）
- [x] `/metrics` 鉴权 + baseline 判定
- [x] TG `secret_token`：setWebhook 带上 + 入站校验
- [x] 未授权私聊提示限频
- [x] Emby Secret 请求头 + 面板说明
- [x] 设计文档「待用户决定」第 1、3 项标注已实现
- [x] `npm run pr:gate`、推送、开 PR（base `fix/cd2-delivery`）：PR #297

## 升级影响（写进 PR）

- 没配 Forward Token 的部署升级后 `/forward` 全部 401：在配置页设置 Forward Token，并在 Forward App 里填同一个值；或者显式打开「允许 Forward 无 Token 访问」。
- 有 Prometheus 抓 `/metrics` 的：设置 `METRICS_TOKEN`，抓取配置加上 Bearer。
- TG webhook 模式：升级后第一次启动会重新 `setWebhook`。如果这一步失败（连不上 Telegram API），入站消息会被 403，直到重新保存 Telegram 配置或重启。

## 剩余风险

后续分支的处理情况写在每条后面（汇总见 `2026-11-05-remaining-risks.md`）。

- 限流按 IP：反向代理后面没配可信代理（`WEBHOOK_TRUST_PROXY_HEADERS` + `WEBHOOK_TRUSTED_PROXY_IPS`）时，所有请求都是代理的 IP，攻击者可以把正常用户一起锁 10 分钟。
  → 缓解（ea29feac、068bfd23）：检测到「私网来源带了代理头却没被采信」时配置页提示怎么配；XFF 从最右边往左找。没按提示配之前风险照旧。
- Rex 用户名不一致和 MediaHelp 登录失败的响应体不同（原有行为），仍能区分「用户名错」和「密码错」，限流只是把试探速度压到每 10 分钟 5 次。
  → 已修（4c916868、08109070）：两种失败返回同一个响应。
- MediaHelp 本身连不上时，`login_mediahelp` 同样返回失败，也会计入限流；MediaHelp 恢复后最多要等 10 分钟才能再测登录（登录成功会清零）。
  → 已修（8bfc91c0、87184ac0）：连不上回 502、不计入失败次数、不发「登录失败」通知。
- 失败通知被限频合并后，如果之后再没有失败，合并的次数只在日志里，不会再发 TG。
  → 已修（e7a58d28）：限频期结束时补发一条汇总。
- `METRICS_TOKEN` 只能写 `.env`，配置页没有这一项（只给 Prometheus 用，没做 UI）。
  → 已修（f03d4460、5c8350d5）：配置页 Webhook 面板可以改，不用重启。
- TG webhook 模式下没配 `TG_BOT_TOKEN` 时入站一律 403（这种配置本来也收不到、回不了消息）。
  → 不改（设计如此）；7096bc1a 让这种配置不再每 5 分钟重试 webhook 登记。
- （「不改的」里的）管理后台 `/admin/login` 没有限流。
  → 已修（3fe3907f）：同一来源 IP 10 分钟失败 5 次锁定。
