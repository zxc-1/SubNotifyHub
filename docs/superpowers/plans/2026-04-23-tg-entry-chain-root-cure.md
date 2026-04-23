# TG Entry Chain Root Cure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 tg entry-chain owner 模块改回普通显式模块，删除 `*_deps.py` 中间态并把测试 seam 改成显式 patch 契约。

**Architecture:** `dispatcher`、`router`、`dispatch_message` 直接持有自身协作者名字；测试只 patch 这些显式名字。重模块的低频分支允许局部显式 import，但不再通过 module-level registry 或 `__getattr__` 导出。这样 owner 模块回到可读、可 patch、可追踪的普通模块形态。

**Tech Stack:** Python, pytest, monkeypatch

---

### Task 1: 先把失败测试写出来

**Files:**
- Modify: `tests/unit/test_app_entry_chain_dependency_registry.py`
- Modify: `tests/unit/test_app_router_live_common_helpers_pr131.py`
- Modify: `tests/unit/test_app_router_direct_submodules_pr132.py`
- Modify: `tests/unit/test_tg_dispatcher_pr2.py`

- [ ] **Step 1: 写失败测试**
- [ ] **Step 2: 跑定向测试，确认它们因旧实现失败**
- [ ] **Step 3: 收敛断言，只验证终局契约，不验证旧 registry 契约**

### Task 2: 重写 owner 模块

**Files:**
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Delete: `tg_bot/app/dispatcher_deps.py`
- Delete: `tg_bot/app/router_deps.py`
- Delete: `tg_bot/app/dispatch_message_deps.py`

- [ ] **Step 1: 直接导入稳定协作者**
- [ ] **Step 2: 删除 `_deps()` / `__getattr__()` / wrapper helper**
- [ ] **Step 3: 对重模块分支改成局部显式 import**
- [ ] **Step 4: 保持业务行为不变**

### Task 3: 清理并修正回归测试

**Files:**
- Modify: `tests/unit/test_app_dispatcher_live_modules_pr103.py`
- Modify: `tests/unit/test_app_dispatcher_live_session_manager_pr124.py`
- Modify: `tests/unit/test_app_router_live_delegates_pr100.py`
- Modify: `tests/unit/test_app_router_live_helpers_pr109.py`
- Modify: `tests/unit/test_app_dispatch_message_live_context_pr130.py`
- Modify: `tests/unit/test_app_dispatch_message_live_helpers_pr106.py`
- Modify: `tests/unit/test_app_dispatch_message_live_parser_pr121.py`
- Modify: `tests/unit/test_app_dispatch_message_live_router_pr101.py`
- Modify: `tests/unit/test_app_dispatch_message_live_session_manager_pr122.py`
- Modify: `tests/unit/test_app_dispatch_message_direct_hotlist_ui_pages_pr185.py`

- [ ] **Step 1: 把 live submodule 契约改成显式 patch 契约**
- [ ] **Step 2: 删除对 `*_deps.py` 的依赖断言**
- [ ] **Step 3: 保留真正的行为回归断言**

### Task 4: 验证

**Files:**
- No code changes required

- [ ] **Step 1: 运行 entry-chain 定向测试**
- [ ] **Step 2: 运行额外受影响的 router/dispatcher/message 回归测试**
- [ ] **Step 3: 如有失败，继续修正直到输出与设计一致**
