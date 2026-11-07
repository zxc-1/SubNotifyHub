# 剩余风险收尾（叠在 #300 上的两个 PR）

用户要求把 #290–#300 剩下的风险全部修掉，产品和设计上的取舍按建议做。分支 `fix/remaining-risks`（工作树 `.worktrees/config-followups`），
叠在 `fix/encrypt-env-credentials`（PR #300）上，拆成两个 PR：

- **PR A**（`f8e14814..5c8350d5`，18 个提交，base #300）：密钥加密补齐、签到进度持久化、改坏的字段能就地恢复、CD2 任务被清出列表时先核对目录、
  Telegram 传输层分清「没发出去」和「说不准」、单条通知送达不明进死信、webhook 登记后台重试、管理后台登录限流、`/debug/*` 要登录、
  导出必须设口令、账号密码整串遮挡、反向代理提示、Forward / Rex 登录几处修正、配置页接上 `/metrics` Token。
- **PR B**（`d489a1d2..`，base PR A）：配置页处理死信、部分送达只留剩下的部分、多渠道超时和 `require_all` 的送达不明、
  改消息只有被明确拒绝才改发、离线回执编辑说不准时改发并删掉原消息、MediaHelp 登录和订阅列表几处、离开配置页的提示、
  worker 被强制停止时记死信、toast 挪到顶部居中。

每个提交的说明里写了改动、测试契约变化和变异检查结果；这里只记取舍和没解决的。前两份计划（`2026-10-30-reliability-followups.md`、
`2026-10-30-security-defaults.md`）的剩余风险已逐条标了处理情况。

## 和 main 上 #306 的重叠（合并前要先处理）

11-01 合进 main 的 #306（5ee1d83d）和这条叠栈各自实现了同几件事：合并通知重试 + 关闭时排空 + 死信、`/debug/*` 复用管理后台登录并整串遮挡、
可信代理后面从右往左取来源 IP。两边接口不一样，`git merge-tree` 对 main 的结果：

- #290 本身就和 main 冲突（GitHub 显示 CONFLICTING，冲突时 CI 不跑，#290 上的绿灯是旧的）：`notifier/notifiers/aggregator.py`、
  `services/runtime/usecases.py`（重建通知链），另有 `frontend/src/features/crawler/api.ts` 和它的单测（两边各加了一个超时常量，两个都留即可）。
- 往上一层层多出来：#298 起 `notifier/worker_deadletter.py`、`tools/replay_deadletter.py`；#300 起 `api/debug.py`；
  PR B 起 `core/webhook_security.py`、`notifier/notifiers/composite.py` 和它的单测。

两边的差别（解冲突时要取舍的）：

- 合并通知：#306 是 `AggregationDelivery` + 死信 kind `aggregate_notification`（schema `notification_content.v1`），`aclose(timeout)` 排空；
  叠栈是 `_deliver` 重试 + kind `aggregate`，`flush_pending`，配置页死信、部分送达、送达不明都建在这套上面。
- 重建通知链：#306 先 `aclose()` 旧的再换；叠栈（#298）把缓冲转给新链，不丢不提前发。
- 来源 IP：#306 转发链里有不是 IP 的段、或全是可信代理时返回 `unknown`（IP 白名单直接拒）；叠栈回落到直连地址，另外多了「可能在反向代理后面」的提示和 uvicorn `--no-proxy-headers`。
- 多渠道并行：#306 给并行子任务的清理加了取消保护（清理途中再被取消也等子任务收完）；叠栈改成一次 gather、逐个记原始取消。

建议：以叠栈的实现为底（功能是超集，配置页死信和部分送达都依赖它），把 #306 独有的几条搬过来：读得懂 `aggregate_notification` 的旧死信、
UTF-8 坏行处理、并行清理的取消保护、来源 IP 遇到异常转发链返回 `unknown`；#306 的测试保留，只改接口形状不同的地方、不放宽断言。
从 #290 开始逐层 `git merge origin/main`（或下一层）解冲突，不强推。这等于替换掉已经合进 main 的 #306 实现，要用户确认后再做。
生产镜像最后一次构建是 10-25（14c352ac），在 #306 之前，生产上没有 #306 格式的死信；在这之前用 main 构建新镜像的话就会有。

## 按建议做的取舍

- **toast 挪到顶部居中**（af076be5）：原来在右下角，盖住抽屉的「关闭」和浮动面板的按钮（#191 为此把整块 toast 设成不接鼠标，
  结果 × 只能用键盘关）。实测 6 个位置 × 3 个视口 × 10 个场景 × 3 种长度：右下角 × 压住交互元素 12 次（其中 9 次是浮层按钮），
  顶部居中 15 次全是页面内容（页签、卡片标题），0 次浮层按钮。顶部那块加了毛玻璃，免得底下的字透出来。
- **编辑结果说不准时改发新回执、删掉原消息**（397d10f1、96b37bd5、f6039264）：只用在「任务已经提交、回执是唯一结果」的离线提交三处。
  新回执确认发出去才删旧的；改发拿回来的 ID 跟原消息相同不删；删除失败只告警。
- **目录选择消息「未确认渲染成功」不改**：这一步还没提交任务，误报失败最多让用户重发一次链接，`_append_to_active_picker` 会接上已有会话。
- **MediaHelp 账号密码保存后提示要重启，不做热加载**：401 后自动重新登录用的账号密码只在启动时读一次，热加载要动 `services/runtime`（高风险目录）。
  提示是准的（1a7debcf 补了用例）。
- **OpenAPI 漂移不在这里重新生成**：`frontend/openapi.json` 和后端不一致是 920110ef（已在 base 里）带进来的，
  dedup 那部分媒体管理的几个 PR（#287、#296、#314）已经各自带上；`posters/deliver` 的 requestBody 和 `info.version` 没有 PR 修。
  建议媒体管理叠栈合并后单独开一个 PR 重新生成。CI 只比对 `src/types/api.ts` 和提交的 `openapi.json`，不比对后端，加这道门禁要先确认。

## 没解决的

### 通知

- 两个及以上真渠道、有渠道收到有渠道失败时按送达不明，死信留整条（85e3dc61 写明了）。按渠道分开记死信要另行设计。
- 发送途中被取消的渠道按「可能已送达」记进死信，等人核对，不自动重发。
- 正常停止会等队列发完；`docker-compose.yaml` 没设 `stop_grace_period`，Docker 默认 10 秒后 SIGKILL，队列很长时被强杀的部分没持久化、补不回来
  （81a3d39d 只覆盖到「worker 被取消」）。建议把 `stop_grace_period` 调到 60 秒，这会改默认部署，要用户确认。
- webhook 模式处理 update 遇到网络类错误（`httpx.HTTPError`）直接按失败处理；轮询模式对同一个 update 重试 3 次（6b7e6288 写明了）。

### Telegram 消息

逐个看了所有按钮回调和「最终回执只靠一次编辑」的地方，找的是四类问题：编辑结果说不准时消息停在「处理中」（用户以为没提交又重提）、
处理完以后晚到的点击（连点、轮询模式排在后面的那下）把回执改成「已过期」、群里别人点的按钮把发起人的消息改掉、同一个操作执行两次。
修掉的：2f7958b3（进度消息的最终回执）、d2569ef2（HDHive 获取 / 解锁）、97099c2f（HTTP 其他链接）、803e73b8 和 97aef403（秒传选择清单）、
5697fd87（115 重复确认）、e3bf9431 和 af3ff999（分享选择）、61b34d6c（回调提示的弹窗参数，以前每次 TypeError 被吞掉）、
242a6451（按钮会话分清已处理 / 已过期 / 别人点的）、7ee02933（HDHive 会话过期）、fec877d7（类型汇总卡）、393dcb7e（MediaHelp「▶️ 执行」）。

没改的：

- 「已处理」的记录（按钮会话、分享候选、115 重复确认、秒传选择清单）只在进程内、记 30 分钟：重启以后晚到的点击按过期处理，和以前一样。
  部署是单进程，没有跨进程不一致的问题。
- 采集计划的「立即运行」（TG 按钮）：同步等最多 120 秒、没挡连点、结果编辑说不准不改发。main 上 #304 / #312 重写了这一段
  （`_run_plan_and_report`、`PlanRunBusyError`），这条栈在它们之前，rebase 到 main 以后按新代码再修。生产爬虫按用户的决定保持关闭。
- 改发新回执和删原消息都失败（Telegram 两次都连不上）时，消息停在原来的状态，只记告警。
- 回调应答（「正在处理中，请勿重复点击」等）是尽力而为，应答丢了用户只看到按钮转圈；不影响操作本身。
- 后台任务的「取消」挡不住已经发给 115 的提交（提示里写明了「已经在执行的会做完，结束后会说明」）。

### MediaHelp / Forward

- 订阅列表有一页没读全时，发分享链接统一请用户稍后重发（87e44681）。以前条目恰好在前几页时会照常加链接，现在也要重发。
- Forward 客户端测试登录拿到的 token 写 `.env` 失败时只记警告：这次能用，重启后要重新登录（e1bc393d 写明了，回 500 会让客户端整个登录不上）。

### 配置页

- 热应用、后置钩子失败（「配置热应用失败: …」）不对应到字段，原样显示。
- 这个叠栈不含 #288（顶栏滚动遮罩），手机上配置页左侧服务列表滚动时文字会和顶栏重叠。叠上 #288 的遮罩重拍过，不重叠；rebase 到含 #288 的 main 后自然消失。
  `config.css` 里的 `.legacy-page-config .topbar` 选择器匹配不到顶栏（顶栏不在那个容器里），是死代码，没动。
- 手机上 toast 会短暂盖住顶部的页签或卡片标题（只有 20px 的 × 接鼠标，底下的页签照样点得到）。
- Playwright 自带的 headless shell 不画 `backdrop-filter` 的模糊，CI 验不了 toast 的毛玻璃；本地用真 Chrome（`channel: 'chrome'`）看过。

## 没在真实环境验证的

- CD2 两种投递模式、任务被清出离线列表时先核对目录（80d66a58）：只有单测和协议层测试，没连真实 CD2。
- TG webhook 的 `secret_token`、登记失败后台重试：没对真实机器人调过 `setWebhook`。
- HDHive 签到排队、进度落盘：没用真实账号跑。
- MediaHelp 登录的几种失败（429、5xx、连不上、token 没写进 `.env`）：只对假服务测过。
- Emby 自带的 Webhook 能不能加自定义请求头：官方文档没写，没在真实 Emby 上试，`?token=` 继续保留。
- Telegram 按钮和回执：编辑说不准（5xx、429、没响应）时改发、晚到的点击、群里别人点，都只替换了 Telegram 接口测，没对真实机器人复现过。
- HDHive 同一个资源再解锁一次会不会再扣积分：没用真实账号试。这边已经挡住同一个资源同时解锁两次，解锁后把链接写回会话。

## 部署后要做的

- 降级到不支持加密的旧镜像前，先在新镜像里执行 `docker exec -u appuser subnotifyhub python -m tools.env_secrets decrypt --apply`。
- 有 Prometheus 抓 `/metrics` 的：在配置页 Webhook 面板设置 `METRICS_TOKEN`，抓取配置加 Bearer。
- 没配 Forward Token 的：升级后 `/forward` 全部 401，在配置页设置 Forward Token（Forward App 里填同一个值），或显式允许无 Token 访问。
- TG webhook 模式：升级后第一次启动会带 `secret_token` 重新 `setWebhook`；失败会在后台重试，期间入站消息被 403。
- 用 `network_mode: host`、反向代理和服务在同一台机器上的：uvicorn 改成 `--no-proxy-headers`（068bfd23）后不再按默认的
  `FORWARDED_ALLOW_IPS=127.0.0.1` 改写来源地址。升级后在配置页 Webhook 面板打开「部署在反向代理后面」，把 `127.0.0.1` 填进「可信代理 IP」，
  否则所有请求都按 127.0.0.1 算：一个人输错密码大家一起被限流，Emby 的 IP 白名单也对不上。仓库自带的 `docker-compose.yaml`
  是 bridge 网络加端口映射，直连地址不是 127.0.0.1，不受影响。
- 反向代理前面还有 CDN 的：来源 IP 从右往左跳过可信代理取第一个，要把 CDN 回源的地址段也填进「可信代理 IP」，不然取到的是 CDN 节点的地址。
