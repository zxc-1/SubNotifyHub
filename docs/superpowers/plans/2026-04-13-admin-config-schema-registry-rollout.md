# Admin Config Schema Registry Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `admin/routes_config.py` 从“手工 mapping + 手工 codec + 特例 merge 大杂烩”收成 `registry + schema + codec + route thin facade` 结构，让新增配置项不再到处补洞。

**Architecture:** 这份计划不改外部 API 返回 shape，而是先在 `services/admin_config` 下建立字段注册表和 codec，再逐步把 `routes_config.py` 的 mapping、敏感字段、env 编解码和 HDHive 特例迁进去。最后 route 文件只保留 endpoint 和 usecase wiring。

**Tech Stack:** Python 3.12、pytest、FastAPI admin routes、schema/codec registry、repo-local modularity guardrails

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

## File Map

- Create: `services/admin_config/field_registry.py`
- Create: `services/admin_config/schema.py`
- Create: `services/admin_config/env_codec.py`
- Create: `services/admin_config/hdhive_accounts.py`
- Create: `tests/unit/test_admin_config_registry_roundtrip.py`
- Modify: `admin/routes_config.py`
- Modify: `services/admin_config/usecases.py`
- Modify: `tests/unit/test_admin_config_usecases_pr4.py`
- Modify: `tests/unit/test_unified_config_api.py`
- Modify: `tests/property/test_unified_config_properties.py`

### Task 1: 先把 field registry 建起来，别再让 route 文件自己维护 mapping 和 sensitive set

**Files:**
- Create: `services/admin_config/field_registry.py`
- Create: `tests/unit/test_admin_config_registry_roundtrip.py`
- Modify: `admin/routes_config.py`
- Test: `tests/unit/test_admin_config_registry_roundtrip.py`

- [ ] **Step 1: 写失败测试，锁配置字段只在 registry 中声明**

```python
from services.admin_config.field_registry import FIELD_REGISTRY


def test_admin_config_registry_contains_core_sections() -> None:
    for section in ("settings", "notifier", "telegram", "cloud115", "forward", "hdhive"):
        assert section in FIELD_REGISTRY


def test_routes_config_no_longer_owns_config_key_mapping_literal() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")
    assert "CONFIG_KEY_MAPPING" not in source
    assert "SENSITIVE_FIELDS" not in source
```

- [ ] **Step 2: 跑测试确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_admin_config_registry_roundtrip.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增字段 registry**

要求：
- 每个字段声明 env key、是否敏感、默认值、是否需重启
- route 文件改为读取 registry，不再内联 mapping 常量

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_admin_config_registry_roundtrip.py \
  tests/unit/test_admin_config_usecases_pr4.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add services/admin_config/field_registry.py admin/routes_config.py tests/unit/test_admin_config_registry_roundtrip.py tests/unit/test_admin_config_usecases_pr4.py
git commit -m "refactor(admin_config): 引入字段注册表"
```

### Task 2: 把 env 编解码和列表/敏感字段策略迁到 codec 层

**Files:**
- Create: `services/admin_config/env_codec.py`
- Modify: `admin/routes_config.py`
- Modify: `services/admin_config/usecases.py`
- Modify: `tests/unit/test_unified_config_api.py`
- Modify: `tests/property/test_unified_config_properties.py`
- Test: `tests/unit/test_unified_config_api.py`
- Test: `tests/property/test_unified_config_properties.py`

- [ ] **Step 1: 写失败测试，锁 `routes_config.py` 不再自持 `_to_env_value` 和 `_mask_if_needed`**

```python
from pathlib import Path


def test_routes_config_no_longer_owns_env_codec_helpers() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")
    assert "def _to_env_value(" not in source
    assert "def _mask_if_needed(" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 codec**

要求：
- 列表字段统一走 registry + codec
- 敏感字段统一由 codec 或 registry 决定 mask
- `AdminConfigUsecase` 默认依赖 codec，而不是 route 文件里的散 helper

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py \
  tests/unit/test_admin_config_usecases_pr4.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add services/admin_config/env_codec.py admin/routes_config.py services/admin_config/usecases.py tests/unit/test_unified_config_api.py tests/property/test_unified_config_properties.py
git commit -m "refactor(admin_config): 收口配置编解码策略"
```

### Task 3: 把 HDHive 多账号特例迁到专用模块，并用 schema 驱动 `build_unified_config`

**Files:**
- Create: `services/admin_config/schema.py`
- Create: `services/admin_config/hdhive_accounts.py`
- Modify: `admin/routes_config.py`
- Modify: `services/admin_config/usecases.py`
- Modify: `tests/unit/test_admin_config_usecases_pr4.py`
- Test: `tests/unit/test_admin_config_usecases_pr4.py`
- Test: `tests/unit/test_admin_settings_test_emby_endpoint.py`

- [ ] **Step 1: 写失败测试，锁 route 文件不再内联 HDHive 账号 merge / parse**

```python
from pathlib import Path


def test_routes_config_no_longer_owns_hdhive_account_merge_logic() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")
    assert "def _parse_hdhive_accounts_raw(" not in source
    assert "def _merge_hdhive_accounts(" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_admin_config_usecases_pr4.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 HDHive 账号模块和 schema dump**

要求：
- `build_unified_config()` 通过 schema dump 组装 section
- HDHive 特例逻辑迁到 `services/admin_config/hdhive_accounts.py`
- route 文件只负责 wiring

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_admin_config_usecases_pr4.py \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  admin/routes_config.py \
  services/admin_config/usecases.py \
  services/admin_config/field_registry.py \
  services/admin_config/env_codec.py \
  services/admin_config/schema.py \
  services/admin_config/hdhive_accounts.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add services/admin_config/schema.py services/admin_config/hdhive_accounts.py admin/routes_config.py services/admin_config/usecases.py tests/unit/test_admin_config_usecases_pr4.py tests/unit/test_unified_config_api.py tests/property/test_unified_config_properties.py
git commit -m "refactor(admin_config): 用 schema 收口统一配置入口"
```
