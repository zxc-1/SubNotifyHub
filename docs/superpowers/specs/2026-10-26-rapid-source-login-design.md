# Rapid 来源引导登录（扫码）设计

## 背景

Rapid 九个分享来源目前只能手贴 Cookie/令牌，小白难以完成。codex m5 分支有授权会话框架（AuthMethod、ConnectionWizard），但除 115 外的来源只声明了方法、未实现；百度 OAuth PKCE 需要开发者 AppKey，且未提交。本设计在不新增数据库表、不新增生产依赖的前提下，为支持官方扫码的来源提供 App 扫码登录，其余来源保留手动填写并补「如何获取」指引。

## 方案

- 后端 `services/netdisk_rapid/login/`
  - `SourceLoginService`：进程内会话（单容器部署不变量），`start / poll / cancel / close`。会话 id 为 `secrets.token_urlsafe(24)`；TTL 由来源决定；终态保留 5 分钟后清除；最多 16 个会话，超出先淘汰已结束会话。
  - 每个会话一个独立 `httpx.AsyncClient`（独立 Cookie jar、`follow_redirects=False`，结束即关闭），不复用进程共享 client（共享 client 跟随重定向且 Cookie jar 进程级共享）。
  - 轮询由前端 GET 驱动，服务端节流 1.5 秒；连续 3 次上游异常判失败，日志脱敏、对外只给通用文案。
  - 每个会话一把锁：轮询在途时取消/过期只改状态，client 由持锁的轮询结束后关闭；等待上游期间会话已结束的，迟到结果（含授权）一律丢弃，不写凭据。
  - 授权成功后服务端调用 `RapidCredentialStore.configure_source` 写入；adapter 声明 `owned_fields`，未返回的自有字段显式清空，避免旧账号令牌残留；`temp_dir_id` 等用户字段不动。
  - 二维码由服务端生成：`qrcode`（requirements.lock 已随 p115client 锁定 8.2）SVG 工厂，data URI 返回，`qr_image` 不过脱敏正则。
- 接口（沿用 `/api/netdisk-rapid` 管理员鉴权与 envelope）
  - `POST /login-sessions {provider_id, method:"qr"}` → 会话视图 + `qr_image`
  - `GET /login-sessions/{id}` → 会话视图（`pending/scanned/authorized/expired/failed/cancelled`）
  - `DELETE /login-sessions/{id}`
  - `GET /capabilities` 每个来源增加 `login_methods`；`/sources` 不变。
  - 会话视图只含 id、来源、方法、状态、文案、过期时间、`configured`，永不含凭据。
- 前端
  - `useSourceLogin`：取码、2 秒轮询、倒计时、代际计数丢弃过期响应、卸载取消会话、授权后清掉二维码。
  - `RapidSourceQrLogin`：白底二维码卡片、已扫码/过期覆盖层、步骤说明、`role=status` 播报。
  - `RapidSourceDrawer`：有 `login_methods` 时默认「扫码登录」，可切「手动填写」；扫码态不显示保存按钮。
  - 「如何获取」：`rapidSourceGuides.ts` 存九个来源的网页版取材料步骤（字段名与表单标签一致），`RapidSourceGuide` 在手动填写页折叠展示，未配置默认展开；控制台命令一键复制，只用文本插值渲染。

## 来源接入

每个来源 adapter 只用官方端点，排除第三方中转/续期服务；协议依据与可信度记录在 adapter 模块头注释与对应协议测试中。无法扫码的来源保留手动填写 + 获取指引。

| 来源 | 方式 | 保存字段 | 扫码后的交换 |
| --- | --- | --- | --- |
| 夸克 / UC | CAS 扫码 | `cookie`（须含 `__pus`） | `account/info` + `clouddrive/config` 下发 Cookie |
| 123云盘 | 网页扫码 | `access_token`、`auth_protocol` | 结果直接是网页 Bearer token |
| 阿里云盘 | 通行证扫码 | `refresh_token`、`access_token`、`user_id`、`drive_id` | bizExt 刷新令牌 → 换令牌 → `user/get` 取盘 |
| 光鸭网盘 | 设备码授权（RFC 8628） | `access_token`、`refresh_token`、`client_id`、`device_id`、`user_id` | 设备号在一次登录内固定并随凭据保存 |
| 百度网盘 | 通行证扫码（官方 PNG） | `cookie`（须含 `BDUSS`、`STOKEN`），并清空账号绑定的 `access_token`/`refresh_token` | `unicast` 长轮询 → `qrbdusslogin` → 网盘首页 SSO 跳转取网盘域 `STOKEN` |
| 天翼云盘 | PC 统一登录扫码 | `cookie`（`COOKIE_LOGIN_USER`）、`session_key`、`session_secret` | `getSessionForPC` 换签名会话 → `ssoLogin` 换网页 Cookie |
| 迅雷 / PikPak | 仅手动 | — | 分享读取要设备绑定的验证签名（`error_code 9`），扫码令牌补不上这份材料 |

- 一次性的确认结果（百度临时 BDUSS、天翼 redirectURL 与会话）存进会话 state，后续交换临时失败时只重试交换；上游明确拒绝时直接失败，提示重新扫码。
- 百度 `unicast` 无事件时挂起约 30 秒返回 `errno=1`：读超时 35 秒并视为继续等待，前端单次轮询超时放宽到 45 秒。
- 跟随跳转一律手动、只在本网盘域名内（`*.baidu.com`、`*.189.cn`）；Cookie 用 jar 自身的域名/路径规则计算，避免混入通行证域的同名 Cookie。
- 实测范围：七个来源均用官方端点完成取码 + 首轮轮询（pending）；天翼 `ssoLogin` / `getSessionForPC` 的拒绝形态用无效参数实测。
- 真机扫码（2026-10-26/27）：百度成功。天翼手机确认、`getSessionForPC` 成功，但 `ssoLogin` 换不到 `COOKIE_LOGIN_USER`：跟完跳转后实测逐跳为 `302 ssoLogin → 301 / → 301 /web → 200 /web/`，全程无 Set-Cookie（会话被接受，但不下发网页 Cookie；无效 sessionKey 才回 400 `InvalidSessionKey`）。
- 天翼网页 Cookie 现为两步：先试 `ssoLogin`（跟随 189.cn 内跳转）；拿不到再走网页端 SSO——`loginUrl.action → unifyAccountLogin → callbackUnify`，凭扫码确认响应下发的 `SSON` 自动登录并下发 `COOKIE_LOGIN_USER`（ChenyangGao/p189client：`login_qrcode_state` 收确认响应 Cookie、`login_with_sso_cookie` 凭 SSON 登录）。两步都失败时日志记两段逐跳（状态码 / 主机+路径 / Cookie 名 / 上游错误码）和 jar 里有无 SSON，不含 Cookie 值与查询串。待真机复测。

## 不变量与风险

- 凭据不进浏览器、URL、localStorage、日志；登录失败不回显上游错误。
- 进程重启丢失进行中的扫码会话（重新扫码即可），不影响已保存凭据。
- 扫码登录依赖官方未公开协议，可能因风控/改版失效；失效时前端回落手动填写。
- `qrcode` 由 `login/qr.py` 直接 import，已在 `requirements/requirements.txt` 显式声明 `qrcode==8.2`（与 `requirements.lock` 一致，不改变安装集合）。
- 光鸭账号接口返回 401 时，wire 层用 `refresh_token` 续期一次并重放该请求（401 在执行前拒绝，重放不会重复复制/删除）；轮换后的令牌经 `RefreshCredentialTracker` 写回存储。续期被拒（`invalid_grant`）才需要重新扫码；受管账号的只读租约仍不续期。
- 百度交换完成后先用转存同款 `pan.baidu.com/api/loginStatus` 确认能拿到 `bdstoken` 再保存；拿不到（实测无效 Cookie 返回 `errno=-6`）即失败并提示改用手动填写。
- 续期写入的 `expires_in` / `token_type` 等不在可配置字段里；清除全部可配置字段时整份凭据一并清除，来源回到「未配置」。
- httpx 0.28 传 `params={}` 会清掉 URL 自带的查询串；登录请求无参数时必须传 `None`（`login/web.py`）。
