# Share Hotpath Deproxy Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `share` 主链从“模块级代理 + 延迟 import + 超长 orchestration 文件”收成显式依赖对象和阶段 owner，重点治理 `callbacks.py`、`parser_share.py`、`decision_rules.py` 三个热点。

**Architecture:** 这份计划是 `2026-04-12-hotspot-governance-tg-entry-chain-rollout.md` 的后续治理，不重复旧 plan 已完成的入口行为锁，而是继续把代理层压缩到兼容边界，把 `callbacks.py` 的 `import_module` 代理迁到专用 compat 文件，再把 `parser_share.py` 和 `decision_rules.py` 各自拆成更清晰的阶段 owner。

**Tech Stack:** Python 3.12、pytest、Telegram bot feature modules、share resolver usecases、repo-local modularity guardrails

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

**Preconditions:** 这份计划虽然位于 `Wave 3`，但仍受 remediation spec 中 `Parser gate` 约束；涉及 `callbacks.py`、`parser_share.py`、`decision_rules.py` 的 task，只有在 parser corpus / contract / output shape 锁已到位后才能启动。

## File Map

- Create: `tg_bot/features/share/callback_deps.py`
- Create: `tg_bot/features/share/callback_compat.py`
- Create: `tg_bot/features/share/callback_commit.py`
- Create: `tests/unit/test_share_callbacks_dependency_registry.py`
- Create: `tests/unit/test_parser_share_dependency_boundary.py`
- Create: `tests/unit/test_share_decision_rules_owner_boundary.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `application/usecases/share_resolver/decision_rules.py`
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Modify: `tests/unit/test_common_parser_live_patterns_pr120.py`
- Modify: `tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py`
- Modify: `tests/unit/test_share_resolver_hotspots_pr16.py`

### Task 1: 先把 `callbacks.py` 的模块级代理层收进 `callback_compat.py`

**Files:**
- Create: `tg_bot/features/share/callback_deps.py`
- Create: `tg_bot/features/share/callback_compat.py`
- Create: `tests/unit/test_share_callbacks_dependency_registry.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_share_callbacks_dependency_registry.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`

- [ ] **Step 1: 写失败测试，锁 `callbacks.py` 不再直接持有 `_xxx_module()` 代理族**

```python
from pathlib import Path


def test_share_callbacks_moves_module_proxy_helpers_into_compat_layer() -> None:
    source = Path("tg_bot/features/share/callbacks.py").read_text(encoding="utf-8")
    assert "def _share_submit_workflow_module()" not in source
    assert "def _pick_ui_module()" not in source
    assert "def __getattr__(name: str)" not in source
```

- [ ] **Step 2: 跑测试确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_callbacks_dependency_registry.py \
  tests/unit/test_share_callbacks_pr2.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，引入 `ShareCallbackDeps` 和 `callback_compat.py`**

```python
@dataclass(slots=True)
class ShareCallbackDeps:
    build_share_entry_trace: Callable[..., dict[str, Any]]
    tg_answer_callback: Callable[..., Awaitable[Any]]
    ...


def build_share_callback_deps() -> ShareCallbackDeps:
    ...
```

要求：
- `callbacks.py` 默认通过 `build_share_callback_deps()` 获取依赖
- 历史代理导出迁到 `callback_compat.py`
- 新代码禁止 import `callback_compat.py`

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_callbacks_dependency_registry.py \
  tests/unit/test_share_callbacks_pr2.py \
  tests/unit/test_tg_share_entry_workflow.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/share/callback_deps.py tg_bot/features/share/callback_compat.py tg_bot/features/share/callbacks.py tests/unit/test_share_callbacks_dependency_registry.py tests/unit/test_share_callbacks_pr2.py
git commit -m "refactor(share): 收口 callbacks 依赖代理层"
```

### Task 2: 把 `parser_share.py` 的清洗/解包/密码合流边界钉死

**Files:**
- Create: `tests/unit/test_parser_share_dependency_boundary.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tests/unit/test_common_parser_live_patterns_pr120.py`
- Test: `tests/unit/test_parser_share_dependency_boundary.py`
- Test: `tests/unit/test_common_parser_live_patterns_pr120.py`

- [ ] **Step 1: 写失败测试，锁 `parser_share.py` 只保留 parser owner，不再散落多组动态依赖入口**

```python
from pathlib import Path


def test_parser_share_keeps_dependency_boundary_small() -> None:
    source = Path("tg_bot/common/parser_share.py").read_text(encoding="utf-8")
    assert source.count("import_module(") <= 3
```

- [ ] **Step 2: 跑测试确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_parser_share_dependency_boundary.py \
  tests/unit/test_common_parser_live_patterns_pr120.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，把 URL/pattern/message-normalizer 依赖收成显式 seam**

要求：
- 抽 `ParserShareDeps` 或等价 seam
- `_clean_share_url`、`_unwrap_115_login_redirect`、`_merge_multiline_share_passwords` 不再各自触发分散的动态模块依赖
- 保留 parser 现有行为，不改 contract shape

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_parser_share_dependency_boundary.py \
  tests/unit/test_common_parser_live_patterns_pr120.py \
  tests/unit/test_share115_parse.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/common/parser_share.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/common/parser_share.py tests/unit/test_parser_share_dependency_boundary.py tests/unit/test_common_parser_live_patterns_pr120.py
git commit -m "refactor(parser): 收口 share parser 依赖边界"
```

### Task 3: 继续把 `decision_rules.py` 从大一统决策包拆成显式 owner

**Files:**
- Create: `tests/unit/test_share_decision_rules_owner_boundary.py`
- Modify: `application/usecases/share_resolver/decision_rules.py`
- Modify: `tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py`
- Modify: `tests/unit/test_share_resolver_hotspots_pr16.py`
- Test: `tests/unit/test_share_decision_rules_owner_boundary.py`
- Test: `tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py`

- [ ] **Step 1: 写失败测试，锁 `decision_rules.py` 不再同时持有 ports access、candidate policy、result shaping 三类职责**

```python
from pathlib import Path


def test_decision_rules_no_longer_owns_multiple_policy_families() -> None:
    source = Path("application/usecases/share_resolver/decision_rules.py").read_text(encoding="utf-8")
    assert "def _load_" not in source
    assert "import_module(" not in source
```

- [ ] **Step 2: 跑测试确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_decision_rules_owner_boundary.py \
  tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，拆出 policy/result/ports seam**

推荐拆分：
- `application/usecases/share_resolver/decision_policy.py`
- `application/usecases/share_resolver/decision_result.py`
- `application/usecases/share_resolver/decision_ports.py`

要求：
- `decision_rules.py` 退化成 facade
- 不新增新的动态代理层

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_decision_rules_owner_boundary.py \
  tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py \
  tests/unit/test_share_resolver_hotspots_pr16.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  application/usecases/share_resolver/decision_rules.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/decision_rules.py tests/unit/test_share_decision_rules_owner_boundary.py tests/unit/test_share_resolver_decision_rules_direct_ports_access_pr273.py tests/unit/test_share_resolver_hotspots_pr16.py
git commit -m "refactor(share_resolver): 收口 decision rules owner"
```
