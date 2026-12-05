# 第六轮剩余风险：可靠性（PR D）

用户要求把第六轮报告里的「剩余风险」和 verify 补充的几条按建议全部处理。安全相关的在 `fix/security-defaults`（#297），凭据加密单独开 PR。本分支 `fix/reliability-followups` 叠在 #297 上。

## 改什么

1. **合并通知只在确定没送达时重试**（`notifier/notifiers/aggregator.py`）
   - 现状：`RetryableNotifyError`（429、5xx、网络异常）和 `TimeoutError` 都会重试。5xx、读超时、`CompositeNotifier` 的 `wait_for` 超时都可能是「其实已经发出去了」，重试会重复发。
   - 改法：`RetryableNotifyError` 加 `not_delivered` 标记，Telegram 传输层在能确定没送达时置 True：429；建连阶段的异常（`ConnectError`、`ConnectTimeout`、`PoolTimeout`）。聚合层只对带这个标记的异常重试；其余可重试的失败直接写死信，`reason=aggregate_delivery_unknown`，日志提示先去 TG 核对再决定要不要重放。
   - 不改 worker 单条通知的重试、也不改 `integrations/telegram_client.tg_call_json` 内部的重试（影响所有 TG 调用，记为剩余风险）。
2. **通知链重建不再丢下旧的聚合缓冲**（`services/runtime/usecases.py` `_rebuild_notifier`）
   - 现状：每次重建都 new 一个 `AggregatingNotifier`，旧实例还在等窗口的组按旧渠道发出（例如改了 `TG_CHAT_ID` 后，缓冲里的几集还发到旧群）。
   - 改法：已有的聚合实例保留，只把它的底层渠道换成新建的（`retarget`），缓冲和定时都不动。聚合窗口改成 0 时也留着这个实例：之后的通知直接透传，退出时 `flush_pending` 仍能发掉关掉之前攒的组（换成不带缓冲的实例的话，退出时没人发它，只能等后台任务被取消后记成死信）。
3. **合并通知的死信可以重放**（`tools/replay_deadletter.py`）
   - 现状：工具把每条死信都 POST 到 `/emby/webhook`；合并通知的死信存的是渲染好的 `NotificationContent`，不是 Emby payload，重放不了。
   - 改法：`--kind aggregate` 时按当前配置直接走通知渠道（跳过聚合和去重），默认仍只预览；预览逐条列出时间、原始 ts、原因、标题（后台任务里 trace_id 可能为空，用 `--since <ts> --limit 1` 只补一条）。演练模式（`NOTIFIER_DRY_RUN`）下拒绝 `--apply`，免得报出假的 sent=N。默认（webhook）模式跳过 aggregate 记录并提示。写死信时 aggregate 的字符串上限放宽到 8000，免得合并后的长文本被截断。聚合器日志里给的是预览命令，确认后再加 `--apply`。
4. **`tg_health` 按当前 Token 发**（`bootstrap/lifecycle_hooks.py`、`integrations/telegram_client.py`）
   - 现状：HDHive 签到通知、115 健康通知用启动时的 Token 建 caller；启动时没 Token 就是 None，之后在配置页填了也不发，要重启。
   - 改法：`TelegramBotCaller` 支持 `token_provider`，每次调用现读 `TG_BOT_TOKEN`；启动时总是创建。没 Token 时安静地返回 None（和原来不发通知一致）。固定 Token 的调用方不受影响。
   - 行为变化：完全没配 TG 时，HDHive 签到有通知要发会记一次「未配置有效的 TG_CHAT_ID」警告（每个进程一次）；原来 caller 是 None，直接不发也不记。
5. **HDHive 签到**（`services/hdhive/checkin_runner.py`、`admin/routes_hdhive.py`、`core/services/hdhive_checkin.py`、HDHive 面板）
   - 手动签到和定时签到共用一把进程内的锁：手动拿不到锁返回 409；定时在线程里等手动这一轮结束再跑，不跳过（已签的账号会返回「已签到」）。
   - 「全部签到」改成后台任务：POST 返回 202 和任务状态，`GET /admin/api/hdhive/checkin/job` 查进度；前端每 2 秒轮询，重新打开面板时接着显示。去掉按账号数放大的超时。单账号签到仍然同步。
   - 前端：按钮显示「签到中 已签/总数」，跑的时候单账号按钮也禁用；签完弹一次汇总。跟的任务 ID 放在 store 里，切走再切回来能接上。409 弹黄色提示（不当失败），并查一下好显示占着锁的那一轮。服务端找不到在跟的任务（重启过）时提示以卡片上的「上次签到」为准。打开面板时已经结束、又不是这里发起的那一轮不覆盖卡片。
6. **配置保存的报错**（`frontend/src/features/config`）
   - 后端 `invalid config value: hdhive.checkin_cron` 这类报错，前端换成「「HDHive」里的「Cron 表达式」值无效」，并切到对应面板、聚焦该字段。字段名后面还带原因的（HDHive 多账号）保留后端原文。
   - 字段组件把校验登记到 store；改过的字段里还有错时，「保存」按钮禁用，提示有几项要先改。
   - 登记的校验和后端一致：strict 数值的上下限和整数、Cron 段数、HDHive 时间窗口（两端都要是 HH:MM，开始早于结束，不管调度方式都校验）；列表按后端的处理方式：Webhook 来源 IP / 可信代理有一项无效就拦，Telegram 群组白名单全部无效才拦，用户白名单不拦（无效项被丢弃）。
   - 只看改过的字段（后端只校验提交的字段）；面板切走、字段卸载后登记仍保留。保存条上方的提示点一下切到那个面板、展开折叠的分区并聚焦；「查看变更」预览里「应用全部」同样禁用，并列出要改的项。
7. **TMDB「未找到」缓存**：核实后不改。缓存键加了 Key 指纹后，部署时旧键全部失效，等于所有标题的缓存提前过期一次；正向缓存 TTL 默认 900 秒、负缓存 180 秒，本来 15 分钟内就会全部重新查询一遍。

## 步骤

- [x] 1 聚合重试只认 `not_delivered`：RED → 实现
- [x] 2 重建通知链时 retarget：RED → 实现
- [x] 3 重放合并通知死信：RED → 实现
- [x] 4 `tg_health` 现读 Token：RED → 实现
- [x] 5 签到共用锁 + 全部签到后台任务 + 前端轮询：RED → 实现
- [x] 6 保存报错友好化 + 有错禁用保存：RED → 实现
- [x] `npm run pr:gate`、推送、开 PR（base `fix/security-defaults`）：PR #298

## 剩余风险

后续分支的处理情况写在每条后面（`fix/encrypt-env-credentials` 之后的叠栈，汇总见 `2026-11-05-remaining-risks.md`）。

- `tg_call_json` 内部对读超时、`ReadError` 等仍会重试（所有 TG 调用共用），同样可能重复发；要改需要先评估网络差的部署会不会因此丢消息。
  → 已修（a3e40817）：会新增消息的接口只在 429 和连接没建起来时重试，其余按「送达不明」返回；编辑类接口照旧重试。
- 合并通知改成「不确定就写死信」后，5xx 和超时导致的死信会变多，需要人工核对后用 `replay_deadletter --kind aggregate --apply` 补发。
  → 已修（d489a1d2）：配置页「通知器」里可以查看、补发、丢弃死信，不用再跑命令。死信变多本身是设计取舍，仍然存在。
- 后台签到任务只在进程内，重启后进度丢失（签到结果仍写在每个账号的「上次签到」缓存里）。
  → 已修（f8ff6a79）：进度写进 KV，重启后查得到停在第几个账号（interrupted）。
- 手动「全部签到」和定时签到几乎同时开始、定时先拿到锁时，手动这一轮记为失败（「签到正在进行」），不会排队重跑；定时那一轮照常签完。
  → 已修（f8ff6a79）：手动这一轮排在定时后面签（waiting）。
- 改坏的字段之后被藏起来（改坏时间窗口再切到 Cron、改坏可信代理再关掉「部署在反向代理后面」）：照样拦保存（后端也会拒绝），但提示只能切到面板，聚焦不到字段，要先切回原来的设置再改。
  → 已修（ee452c75）：保存条里每项可以「恢复原值」，被藏起来时提示会说明。
- 前端列表校验有几处比后端严：IPv6 带 zone（`fe80::1%eth0`）、整数写成 `+123` / `1_000` / 全角数字，后端接受、前端标无效，会误拦保存。反过来前端放过、后端拒绝的（如不连续的掩码 `1.2.3.4/255.0.255.0`）走后端拒绝的提示和定位。
  → 已修（ee452c75）：前端按 Python `int()` 的规则解析，IPv6 zone 也算有效。
- 后端严格重载、热应用或后置钩子失败（「配置校验失败: …」「配置热应用失败: …」）不对应到字段，原样显示、不定位。
  → 部分修（ee452c75）：严格重载拒绝的值能对应回字段并聚焦；热应用、后置钩子失败仍然原样显示、不定位。
- Cron 的错误由面板算好传给字段：面板切走后用的是切走时的结果。切走期间导入配置把 Cron 改对了，提示仍在，点一下切回去就消失。
  → 已修（ee452c75）：字段改收校验函数，按 store 里现在的值算。
