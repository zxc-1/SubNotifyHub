# TG Entry Chain Root Cure Design

**范围**

- `tg_bot/app/dispatcher.py`
- `tg_bot/app/router.py`
- `tg_bot/app/dispatch_message.py`
- 与这三者直接耦合的测试 seam

**目标**

- 彻底移除当前 entry owner 上的中间态依赖注册方案：`*_deps.py`
- 移除 owner 模块上的 `__getattr__` / module proxy helper / registry indirection
- 把测试 seam 从“live module + fake sys.modules + 真路径兜底”改成“显式名字直接 patch”
- 保留必要的局部显式 import，用于避免重模块在非热路径上被无意义提前加载

**非目标**

- 不在本轮顺手治理全仓其他 `__getattr__`、`except Exception`、`warn_once()` 热点
- 不重写业务流程与用户可见行为

**方案对比**

## 方案 A：继续沿用 `*_deps.py` registry

- 优点：改动面小，兼容现有 live-module 测试
- 缺点：只是把动态依赖从 owner 挪到 registry；根因未消失，测试仍围绕模块魔法打转

## 方案 B：owner 直接显式导入，测试直接 patch 普通名字

- 优点：最直白，owner 恢复成普通 Python 模块；测试 seam 显式、稳定、低心智负担
- 缺点：部分旧测试要重写，不再维持“导入 owner 时绝不触发相关模块加载”的旧契约

## 方案 C：保留 owner，但引入新的 runtime/configure API

- 优点：比 registry 更显式
- 缺点：会在现有模块外再造一层注入壳，复杂度比方案 B 更高，收益不成正比

**结论**

- 采用方案 B。
- 稳定、重、低频的依赖允许保留函数内显式 import，例如 `dispatch_message` 中的热榜规则分支；这类局部 import 是普通控制流，不再是 module-level magic seam。

**设计**

## dispatcher

- 直接导入 `process_callback_update`、`process_message_update`、`build_callback_routes`、`extract_inline_keyboard_urls`、`build_log_prefix`、`get_lixian_dir_pick_mode`、`init_db`、`UpdateContext`、`TgOutMessage`、`SESSION_MANAGER`
- 删除 `_deps()`、`__getattr__()`、wrapper helper
- 测试通过直接 patch `dispatcher.<name>` 覆盖协作者

## router

- 直接导入 URL 路由相关协作者与 `TgProgressMessage`
- 删除 `_deps()`、`__getattr__()`、wrapper helper
- 测试不再依赖 live submodule 透传，统一 patch `router.<name>` 或替换 `router.TgProgressMessage`

## dispatch_message

- 直接导入轻量协作者：命令/文本路由、审计、解析、富文本增强、`SESSION_MANAGER`
- 热榜规则分支保留局部显式 import `tg_bot.features.hotlist.ui_pages`
- 删除 `_deps()`、`__getattr__()`、module proxy helper
- 测试改为 patch `dispatch_message.<name>` 或 patch 局部分支使用的显式模块名

**测试策略**

- 先新增/改造测试，证明 owner 不再依赖 `*_deps.py` 和 `__getattr__`
- 把旧的 live-module / fake `sys.modules` 契约测试改写为显式 patch 契约测试
- 保留关键行为回归：
  - `dispatcher` 仍正确分流 callback/message
  - `router` 仍复用进度消息与后台任务协作者
  - `dispatch_message` 仍正确命令分发、文本分发、热榜规则回填
