# Exception Policy Governance Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把关键启动链路、配置链路和 parser 辅助链路的异常策略从“看心情 broad catch”收成显式的 `fail-fast / degrade-with-log / best-effort` 三档矩阵，并把关键目录的新宽泛异常重新锁回 contract。

**Architecture:** 这份计划不追求一次清空全仓 `except Exception`，而是先定义矩阵和 contract，再只处理四条关键链：`bootstrap_app_factory`、`bootstrap_wiring`、`admin/routes_config`、`tg_bot/common/parser_share.py`。其余目录通过工具和 baseline 留待后续波次。

**Tech Stack:** Python 3.12、pytest、repo-local exception scanning、Markdown docs

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

**Machine Truth Sources:** `tools/scan_swallowed_exceptions.py` 在本计划中继续只负责 swallowed exceptions；broad-exception 增量控制继续以 `tools/baselines/broad_exception_paths.txt` 与 `tests/contract/test_no_broad_exception_outside_boundaries.py` 为准。

## File Map

- Create: `tests/contract/test_exception_policy_rollout_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `bootstrap/bootstrap_app_factory.py`
- Modify: `bootstrap/bootstrap_wiring.py`
- Modify: `admin/routes_config.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tools/scan_swallowed_exceptions.py`
- Modify: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
- Modify: `tests/unit/test_admin_config_usecases_pr4.py`
- Modify: `tests/unit/test_common_parser_live_patterns_pr120.py`

### Task 1: 先写矩阵和 contract，明确哪些链路必须 fail-fast

**Files:**
- Create: `tests/contract/test_exception_policy_rollout_contract.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Test: `tests/contract/test_exception_policy_rollout_contract.py`

- [ ] **Step 1: 写失败 contract，锁文档里必须出现三档策略矩阵**

```python
def test_exception_handling_doc_declares_three_policy_tiers() -> None:
    text = Path("docs/EXCEPTION_HANDLING.md").read_text(encoding="utf-8")
    assert "fail-fast" in text
    assert "degrade-with-log" in text
    assert "best-effort" in text
```

- [ ] **Step 2: 跑 contract 确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_exception_policy_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，补矩阵文档**

要求：
- 至少覆盖启动、配置保存、认证、缓存、UI 辅助、parser 纯辅助路径
- 明确哪些目录不允许新增裸 `except Exception`

- [ ] **Step 4: 复跑 contract**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_exception_policy_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add docs/EXCEPTION_HANDLING.md tests/contract/test_exception_policy_rollout_contract.py
git commit -m "docs(exception): 锁定异常策略矩阵"
```

### Task 2: 清 bootstrap 启动链路，关键初始化失败必须 fail-fast

**Files:**
- Modify: `bootstrap/bootstrap_app_factory.py`
- Modify: `bootstrap/bootstrap_wiring.py`
- Modify: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`
- Test: `tests/unit/crawler/test_pr51_no_silent_fallbacks.py`

- [ ] **Step 1: 写失败测试，锁关键启动链路不能无声降级**

```python
def test_admin_credentials_default_password_requires_explicit_policy(...) -> None:
    ...


def test_plugin_loader_failure_only_degrades_when_optional(...) -> None:
    ...
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/crawler/test_pr51_no_silent_fallbacks.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，按矩阵清理**

要求：
- 管理员凭据初始化默认密码策略显式化
- 插件加载失败只在 optional 条件下 degrade
- 关键启动对象失败时抛出明确异常，不再简单 warn 后继续

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/crawler/test_pr51_no_silent_fallbacks.py \
  tests/unit/test_worker_health_route_pr5.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add bootstrap/bootstrap_app_factory.py bootstrap/bootstrap_wiring.py tests/unit/crawler/test_pr51_no_silent_fallbacks.py
git commit -m "fix(bootstrap): 收紧关键启动链路异常策略"
```

### Task 3: 清配置入口和 parser 辅助链，并把 broad-exception 约束继续落在 baseline + contract

**Files:**
- Modify: `admin/routes_config.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `tests/unit/test_admin_config_usecases_pr4.py`
- Modify: `tests/unit/test_common_parser_live_patterns_pr120.py`
- Test: `tests/contract/test_exception_policy_rollout_contract.py`

- [ ] **Step 1: 写失败 contract，锁关键目录 broad-exception 继续受 baseline + contract 约束**

```python
def test_key_paths_do_not_add_new_broad_exception_blocks() -> None:
    baseline = Path("tools/baselines/broad_exception_paths.txt").read_text(encoding="utf-8")
    assert "admin/routes_config.py" in baseline
    assert "tg_bot/common/parser_share.py" in baseline
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_exception_policy_rollout_contract.py \
  tests/unit/test_admin_config_usecases_pr4.py \
  tests/unit/test_common_parser_live_patterns_pr120.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，按矩阵给 `routes_config` 和 `parser_share` 降档**

要求：
- `routes_config` 中配置 decode / status 探测的异常策略明确区分
- `parser_share` 中纯清洗辅助逻辑最多允许 degrade-with-log，不允许吞掉结构性错误后继续装没事
- `scan_swallowed_exceptions.py` 继续只负责 swallowed exceptions，不承担 broad-exception truth source
- broad catch 约束继续通过 baseline + contract 校准关键目录

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_exception_policy_rollout_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py \
  tests/unit/test_admin_config_usecases_pr4.py \
  tests/unit/test_common_parser_live_patterns_pr120.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add admin/routes_config.py tg_bot/common/parser_share.py tools/baselines/broad_exception_paths.txt tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/unit/test_admin_config_usecases_pr4.py tests/unit/test_common_parser_live_patterns_pr120.py
git commit -m "refactor(exception): 收紧配置与parser关键链路异常策略"
```
