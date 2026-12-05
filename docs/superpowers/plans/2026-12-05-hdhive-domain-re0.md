# HDHive 换到 re0.me（2026-12-05）

## 背景

- 12-05 hdhive.com 变成在售的停放页（跳 GoDaddy 出售页），见 `2026-11-05-remaining-risks.md` 的「没解决的 · HDHive」。
- 用户确认 HDHive 已改名 RE0、换到 `https://re0.me`。用浏览器打开核对过是同一个应用：Next.js 页面，`og:site_name` 是 RE0，
  样式类名前缀 `hdhive-`，Cookie 叫 `hdh_*`，登录页的 Telegram 登录挂件是 HDHiveBot。
- 旧代码的三个问题：
  - 地址写死成 hdhive.com（`constants.py`，`service.py` 里还有一处直接写在请求里）。
  - 登录页认不出时照样把用户名和 base64 的密码 POST 过去，拿不到 token 还换指纹重试，一次登录 12～16 次。
  - `fetch_page` 直接请求消息里的地址；登录 Cookie 没有限定域名，旧链接会把登录态带到停放的域名上。

## 改动

1. 地址和认链接放在一处：`tg_bot/common/url_patterns.py` 定义 `HDHIVE_BASE_URL = "https://re0.me"`，`constants.py` 从这里取。
   认 re0.me 和 hdhive.com（含 www）的详情页链接，`extract_hdhive_url` 一律返回 re0.me 上的地址；新增 `canonical_hdhive_url`。
2. 请求只发给 HDHive：
   - `fetch_page` 先把地址换成现在的域名，不是 HDHive 的地址直接拒绝，不开会话。
   - `fetch_main_page` 和链接处理器入口也换一次：升级前存下的重试会话、「打开 HDHive 完成验证」按钮都指向 re0.me。
   - `service.py` 写死的 hdhive.com 改用常量。
3. 登录保护（`auth.py`）：预热 GET `/login` 拿到的不是 HDHive 的登录页就不发账号密码，整次登录直接结束（换指纹只影响登录请求本身）。
   - 认不出的情况：Cloudflare 人机验证（`cf-mitigated: challenge`，或 403 / 429 / 503 带质询页标记）、非 2xx、页面里没有 `/_next/` 脚本（停放页）、打不开。
   - 原因记下来，会话建不起来时报错带上，TG 里看得到「被 Cloudflare 人机验证挡住（HTTP 403），没有发登录请求」。
   - 原来预热失败时照样发登录请求，`test_hdhive_auth_login_contract.py` 那条用例改成不发。

## 没做

- 地址做成可配置：配置页 HDHive 面板要加输入框（前端 `HdhivePanel.vue` + 字段表）。没做，站方再换域名时要改代码出镜像；要做的话单独开 PR。

## Cloudflare 人机验证（12-05 用户选了第 1 条：等站方）

12-05 在本机实测（出口经 Surge 香港节点，浏览器、Node、Python 三者出口 IP 相同）：

- re0.me 所有路径（`/`、`/login`、`/api/*`、`/go-api/*`）对非浏览器客户端都回 Cloudflare 托管质询：HTTP 403，`cf-mitigated: challenge`。
  curl、httpx 都一样，带浏览器 UA 和整套 `sec-*` 请求头、走 HTTP/2、直连另一个 Cloudflare 节点也一样。
- 真浏览器能过质询，拿到的 `cf_clearance` Cookie 有效期一年。同一出口、同一 UA：
  - Node（Playwright 的请求接口）带这个 Cookie 能拿到 200，登录页是完整的 Next.js 页面。
  - Python httpx 带同样的 Cookie 和 UA 仍然 403。
- 结论：只换域名，机器人现在还是登录不了 HDHive。新的登录保护会在第一次 GET 就停下，不发账号密码。
- 可选做法：
  1. 等 RE0 放宽，或问站方有没有给机器人用的接口。不用改代码。
  2. 换一个能模仿浏览器 TLS 的 HTTP 客户端（新的生产依赖），再让用户从浏览器拷 `cf_clearance` 和 UA 填进配置。服务器出口 IP 和浏览器不一样就用不了，IP 变了要重新拷。
  3. 在服务器上跑无头浏览器（FlareSolverr 之类）自动过质询再转交 Cookie。依赖重，要改部署形态。
- 12-05 用户选了 1：等站方放宽，或问站方有没有给机器人用的接口；2、3 不做，代码不再为过验证改。
  站方放宽以后，部署带这个 PR 的镜像就能用，不用再改代码。查站方放宽了没有（在仓库根目录用和机器人同一套 httpx）：
  `.venv/bin/python3.12 -c "import httpx; print(httpx.get('https://re0.me/login?redirect=/', timeout=20).status_code)"`，
  打印 200 就是放开了（12-05 是 403）。

## 验证

- 新用例 `tests/unit/test_hdhive_domain_re0.py`（30 条）：旧链接改写、别的域名拒绝、处理器和安全验证按钮用 re0.me、
  功能代码里不再写死 hdhive.com、五种认不出的登录页都不发账号密码且只 GET 一次、真登录页照常发、报错带原因、日志不带堆栈和密码。
- unit + contract + integration + property 全量：14933 passed，6 skipped。
- 真站点：用假账号对 re0.me 跑 `_do_login_with_bind_token`：2 次 GET `/login`（动作 ID 识别一次、预热一次）都是 Cloudflare 403，
  0 次带密码的 POST，原因记成「被 Cloudflare 人机验证挡住（HTTP 403）」。
