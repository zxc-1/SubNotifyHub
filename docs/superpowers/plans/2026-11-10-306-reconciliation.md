# 配置页叠栈（#290→#323）和 main 上 #306 合到一起

11-10 用户定了：「合并通知 + 死信」以 #306 为底，把叠栈的三条语义搬上去；debug、来源 IP、多渠道清理照原计划以叠栈为底，搬 #306 独有的几条。
从 #290 开始逐层 `git merge`（#290 合 `origin/main`，上面每层合下一层），不强推；每层本地跑相关测试和门禁，推上去等 CI 绿。

## 为什么改成以 #306 为底

原计划（`2026-11-05-remaining-risks.md`）以为 #306 独有的只有 4 条。细看它在 main 上的 29 个测试，还有叠栈没有的：

- 死信里只存通知的公开字段（`recovery_content`），不带 `source_event`（原始回调，可能有 token）；叠栈用 `model_dump()`，原样写进去。
- 正文完整保存（`preserve_payload`），叠栈按 `_STR_LIMIT` 截断。
- 写死信失败要让人看见（`strict`），写了半截回滚当前这条再重试，UTF-8 坏行不挡后面完整的记录。
- 重复取消只写一次死信（`shield` 同一个写任务），限时关闭（`aclose(timeout)`），关闭后旧实例收到的通知直接发。

叠栈独有、要搬到 #306 上的：

1. 送达说不准（5xx、读超时、渠道超时）不自动重发，记 `aggregate_delivery_unknown`；只有确定没发出去（`not_delivered`）才重试。（PR A / PR B）
2. 部分送达：前面的分段已经发出去时，死信只留没发的部分（`unsent_remainder`），取消时正在发的那段按送达不明记（`cancelled_mid_send_error`）。（PR B）
3. 热重载换下游渠道不丢缓冲、不提前发（`retarget`）。（#298）
4. 配置页「没发出去的通知」能列出、补发 #306 格式的死信（`aggregate_notification` + `notification_content.v1`）。（PR B）

## 逐层

| 层 | 和 #306 重叠的文件 | 怎么合 |
|---|---|---|
| #290 | `aggregator.py`、`lifecycle_hooks.py`、`usecases.py`、`webhook_security.py`、`loop_terminal_flow.py`；前端 `crawler/api.ts` | 聚合器取 main；退出钩子取 main 的 `notifier: close`，保留叠栈的 8 秒限时（Docker 默认 10 秒强杀）；重建通知链取 main 的「先关旧的再换」，保留 #290 的「只在链路相关的键变了才重建」和注册表注入；前端两个超时常量都留。#290 自己的聚合 / 退出钩子测试改成 #306 的接口，断言不放宽 |
| #294 | `loop_terminal_flow.py` | 两边各改各的函数，预计自动合并；跑 CD2 / 115 轮询测试 |
| #297 | `webhook_security.py` | 叠栈为底；搬 #306「转发链里有不是 IP 的段、或全是可信代理时返回 `unknown`」；#306 的来源 IP 测试保留 |
| #298 | 聚合器、`worker_deadletter.py`、`usecases.py`、`replay_deadletter.py`、退出钩子 | 聚合 / 死信写入以 main 为底；搬第 3 条（`retarget`）；补发工具保留叠栈对 webhook / content 死信的改动，聚合死信用 #306 的格式和 `--mode` 补发 |
| #300 | `api/debug.py` | 叠栈为底；#306 的 debug 测试保留，改接口 |
| #317 (PR A) | `debug.py`、`webhook_security.py`、`loop_terminal_flow.py` | 同上；搬第 1 条里 PR A 引入的部分 |
| #323 (PR B) | 聚合器、`composite.py`、死信、补发工具、退出钩子、来源 IP 测试 | 搬第 1、2、4 条；多渠道清理叠栈为底，搬 #306 的「清理途中再被取消也等子任务收完」和「部分子任务没建起来时收掉已经建起来的」 |

## 验证

- 每层：冲突文件相关的单测、#306 带来的测试（`test_notifier_aggregation_delivery.py`、`test_aggregation_deadletter_replay.py`、
  `test_debug_api_security.py`、`test_webhook_security_proxy_allowlists.py`）、ruff、本地门禁，推送时 pre-push 全量。
- 改测试只改接口形状（原因名、payload 路径、钩子名、函数签名），每处改动在提交说明里列出；语义上的取舍（如热重载不提前发）单独写明。
- 最后一层合完后，对 18041 那套验证环境重启一次，看合并通知和死信在真实 Telegram 上的表现。

## 完成情况（11-22～23）

逐层合完，都是 `git merge --no-ff`，没有强推：#290 `1fbbceb3`、#294 `de567cab`、#297 `119cf380`、#298 `1b3e3b82`、#300 `764feb22`、#317 `c90a7242`、#323 `7d564928`、#331 `d7aa9e7a`。
和上面计划不一样的地方：

- 补发工具用 `--aggregated` 选合并通知（不是 `--mode`）；webhook 模式跳过合并通知时提示用 `--aggregated`。
- `/debug/*` 的遮挡串用这边的 `"****"`（和配置页账号密码一致），#306 的测试期望值从 `"<redacted>"` 改成 `"****"`，断言的仍是不透露任何字符。
- 多渠道并行：建任务只建好一部分时回收已建好的；调用方被取消时取消还在发的渠道、等收完尾再往外抛，收尾套 `shield`（`gather` 换成 `shield` + 统一回收）。
- 部分送达在 #306 格式里的样子：`payload` 还是恢复格式，只有 `content` 换成剩下的那段，整条成品在 `original_payload`，`partial_sent=true`。
- 合并通知的死信不抄异常正文（#306 的约束），但留发送层自己拼的 Telegram 错误（`payload.failure.message`，如 `Telegram sendMessage failed: Bad Request: chat not found`，
  地址里的 bot token 照样遮掉），配置页「错误」一栏显示它；其他异常只记类型。
- 配置页：服务停止时已经开始发的合并通知（`aggregate_cancelled` / `aggregate_shutdown` 且 attempts>0）提示「可能已经送到」；补发又只发出去一部分时，
  剩下的另记成同样格式的新死信，追加时和 notifier 用同一把文件锁。
- 顺手修的合并前就有的问题：`test_mediahelp_menu_flow.py` 的假编辑函数要返回 `True`（c94294ba 起 `None` 表示说不准）；
  `test_notifier_aggregation_delivery.py` 顶层先导入两个模块，免得假配置被 `notifier.worker` 绑定后留给后面的测试文件。

验证：每层本地跑相关测试（#323、#331 跑了全量后端：9065 / 9091 passed）、前端 typecheck / lint / 单测、本地门禁在导出副本真跑；#323 这层 20 个变异全部被抓到；
推送前 pre-push 全量（含 e2e 83 个）；在 18041 验证环境（开发测试机器人、只发不收，免得和 18001 抢 getUpdates）上验过合并通知只发一条、
Telegram 拒收进死信、配置页列出并补发成功。

发现的环境问题（不是代码问题）：开发环境和验证环境的 `TG_CHAT_ID` 是同一个 -100 开头的群，Telegram 回 `chat not found`（机器人不在群里），
开发环境的通知一直发不出去；验证时临时把通知会话指到测试机器人的私聊。
