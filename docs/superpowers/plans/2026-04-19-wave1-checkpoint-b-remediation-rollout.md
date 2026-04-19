# Wave 1 Checkpoint B Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复 `Wave 1 / Checkpoint B` 当前的两个已知问题：`Crawler` 写集越界与测试 modularity 阻断，以及 `Admin Config notifier` 真相源漂移。

**Architecture:** 这份计划不是重做 `Wave 1` 两条原始 rollout，而是在通过的 remediation spec 边界内补一个最小修复包。实现分成三段：先修 `Admin Config` 的 dead env key 行为缺陷，再把 `Crawler` 的测试写集与 modularity 收回合法边界，最后统一复跑 `Checkpoint B` 所需验证并回填原 plan。

**Tech Stack:** Python 3.12、pytest、repo-local guardrails、FastAPI admin config、Crawler admin tests

---

**Parent Spec:** `docs/superpowers/specs/2026-04-19-wave1-checkpoint-b-remediation-design.md`

## File Map

- Modify: `services/admin_config/field_registry.py`
- Modify: `services/admin_config/env_codec.py`
- Modify: `services/admin_config/usecases.py`
- Modify: `admin/routes_config.py`
- Modify: `tests/unit/test_unified_config_api.py`
- Modify: `tests/property/test_unified_config_properties.py`
- Modify: `tests/unit/test_admin_config_usecases_pr4.py`
- Modify: `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- Modify: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tests/unit/test_crawler_runs_endpoints_pr2.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_factory.py`

### Task 1: 修正 Admin Config notifier 真相源映射，别再围着 dead env key 打转

**Files:**
- Modify: `services/admin_config/field_registry.py`
- Modify: `services/admin_config/env_codec.py`
- Modify: `services/admin_config/usecases.py`
- Modify: `admin/routes_config.py`
- Modify: `tests/unit/test_unified_config_api.py`
- Modify: `tests/property/test_unified_config_properties.py`
- Modify: `tests/unit/test_admin_config_usecases_pr4.py`
- Test: `tests/unit/test_unified_config_api.py`
- Test: `tests/property/test_unified_config_properties.py`
- Test: `tests/unit/test_admin_config_usecases_pr4.py`

- [ ] **Step 1: 写失败测试，锁 notifier 配置链路必须使用运行时真实字段名**

```python
from services.admin_config.field_registry import FIELD_REGISTRY


def test_notifier_registry_uses_runtime_env_keys() -> None:
    notifier = FIELD_REGISTRY["notifier"]

    assert notifier["notifier_timeout"].env_key == "NOTIFIER_CHANNEL_TIMEOUT_SEC"
    assert notifier["notifier_parallel"].env_key == "NOTIFIER_SEND_PARALLEL"
    assert notifier["notifier_require_all"].env_key == "NOTIFIER_SEND_REQUIRE_ALL"
    assert notifier["notifier_backoff_max"].env_key == "NOTIFIER_RETRY_BACKOFF_MAX_SEC"
    assert notifier["notifier_jitter"].env_key == "NOTIFIER_RETRY_JITTER_RATIO"


def test_notifier_codec_reads_runtime_field_names() -> None:
    settings = SimpleNamespace(
        NOTIFIER_CHANNEL_TIMEOUT_SEC=17.5,
        NOTIFIER_SEND_PARALLEL=True,
        NOTIFIER_SEND_REQUIRE_ALL=False,
        NOTIFIER_RETRY_BACKOFF_MAX_SEC=88.0,
        NOTIFIER_RETRY_JITTER_RATIO=0.25,
    )

    codec = AdminConfigEnvCodec()
    config = codec.build_public_config(settings, projection_fields={"notifier": (
        "notifier_timeout",
        "notifier_parallel",
        "notifier_require_all",
        "notifier_backoff_max",
        "notifier_jitter",
    )})

    assert config["notifier"]["notifier_timeout"] == 17.5
    assert config["notifier"]["notifier_parallel"] is True
    assert config["notifier"]["notifier_require_all"] is False
    assert config["notifier"]["notifier_backoff_max"] == 88.0
    assert config["notifier"]["notifier_jitter"] == 0.25


async def test_save_unified_config_writes_runtime_notifier_env_keys() -> None:
    ...
```

- [ ] **Step 2: 跑测试确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py \
  tests/unit/test_admin_config_usecases_pr4.py
```

Expected:
- FAIL，且失败点明确落在 `registry -> codec -> usecase/save` 链路仍使用错误 notifier env key

- [ ] **Step 3: 写最小实现，修正 registry / codec / tests 契约**

要求：
- `FIELD_REGISTRY["notifier"]` 改为运行时真实 env key
- `codec` 读取和保存都跟随新 key，而不是继续透传 dead key
- 测试 fixture / fake settings 必须使用真实 `Settings` 字段名，不得继续伪造不存在的属性
- 不改页面 API shape

- [ ] **Step 4: 复跑相关测试**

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
git add services/admin_config/field_registry.py services/admin_config/env_codec.py services/admin_config/usecases.py admin/routes_config.py tests/unit/test_unified_config_api.py tests/property/test_unified_config_properties.py tests/unit/test_admin_config_usecases_pr4.py
git commit -m "fix(admin_config): 修正 notifier 配置真相源映射"
```

### Task 2: 把 Crawler Checkpoint B 写集和 modularity 收回合法边界

**Files:**
- Modify: `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- Modify: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tests/unit/test_crawler_runs_endpoints_pr2.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_factory.py`
- Test: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Test: `tests/unit/test_crawler_admin_chains_pr123.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Test: `tests/unit/test_crawler_runs_endpoints_pr2.py`

- [ ] **Step 1: 先补 plan 红线，把已改测试文件逐个纳入原 rollout 的 File Map / Task 边界**

要求：
- 只更新 `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- 明确点名以下文件：
  - `tests/unit/crawler/test_crawler_usecases_config_migration.py`
  - `tests/unit/test_crawler_admin_chains_pr123.py`
  - `tests/unit/test_crawler_admin_handlers_pr10.py`
  - `tests/unit/test_crawler_runs_endpoints_pr2.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_run.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_factory.py`
- 不扩展生产代码写集

- [ ] **Step 2: 写失败测试，锁 Crawler handlers 测试必须通过真实 modularity 门禁**

```python
import subprocess
import sys


def test_crawler_admin_handlers_tests_pass_modularity_gate() -> None:
    cmd = [
        sys.executable,
        "-m",
        "tools.check_modularity",
        "--paths",
        "tests/unit/crawler/test_crawler_usecases_config_migration.py",
        "tests/unit/test_crawler_admin_chains_pr123.py",
        "tests/unit/test_crawler_admin_handlers_pr10.py",
        "tests/unit/test_crawler_runs_endpoints_pr2.py",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
```

- [ ] **Step 3: 跑测试与 modularity 检查，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_admin_chains_pr123.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_runs_endpoints_pr2.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_admin_chains_pr123.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_runs_endpoints_pr2.py
```

Expected:
- FAIL，且 `tools.check_modularity` 当前因为 `test_crawler_admin_handlers_pr10.py` 超线而 FAIL

- [ ] **Step 4: 写最小实现，拆分 `test_crawler_admin_handlers_pr10.py` 并保留当前行为锁**

要求：
- 只允许拆到以下文件：
  - `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_run.py`
  - `tests/unit/test_crawler_admin_handlers_pr10_factory.py`
- 原断言语义、mock seam、测试收集结果都必须保持
- 只在必要范围修正 4 个已改测试文件的导入或共用 helper

- [ ] **Step 5: 复跑相关测试与 modularity**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_admin_chains_pr123.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_admin_handlers_pr10_plan.py \
  tests/unit/test_crawler_admin_handlers_pr10_subscription.py \
  tests/unit/test_crawler_admin_handlers_pr10_run.py \
  tests/unit/test_crawler_admin_handlers_pr10_factory.py \
  tests/unit/test_crawler_runs_endpoints_pr2.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_admin_chains_pr123.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_admin_handlers_pr10_plan.py \
  tests/unit/test_crawler_admin_handlers_pr10_subscription.py \
  tests/unit/test_crawler_admin_handlers_pr10_run.py \
  tests/unit/test_crawler_admin_handlers_pr10_factory.py \
  tests/unit/test_crawler_runs_endpoints_pr2.py
```

Expected:
- PASS

- [ ] **Step 6: 提交**

```bash
git add docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_handlers_pr10_plan.py tests/unit/test_crawler_admin_handlers_pr10_subscription.py tests/unit/test_crawler_admin_handlers_pr10_run.py tests/unit/test_crawler_admin_handlers_pr10_factory.py tests/unit/test_crawler_runs_endpoints_pr2.py
git commit -m "test(crawler): 收口 checkpoint b 测试写集与门禁"
```

### Task 3: 统一复验 Checkpoint B，并把门禁结果拉回绿色

**Files:**
- Modify: `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- Test: `tests/unit/test_unified_config_api.py`
- Test: `tests/property/test_unified_config_properties.py`
- Test: `tests/unit/test_admin_config_usecases_pr4.py`
- Test: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Test: `tests/unit/test_crawler_admin_chains_pr123.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_factory.py`
- Test: `tests/unit/test_crawler_runs_endpoints_pr2.py`

- [ ] **Step 1: 运行 remediation 子集测试，确认两条问题都已收口**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py \
  tests/unit/test_admin_config_usecases_pr4.py \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_admin_chains_pr123.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_admin_handlers_pr10_plan.py \
  tests/unit/test_crawler_admin_handlers_pr10_subscription.py \
  tests/unit/test_crawler_admin_handlers_pr10_run.py \
  tests/unit/test_crawler_admin_handlers_pr10_factory.py \
  tests/unit/test_crawler_runs_endpoints_pr2.py
```

Expected:
- PASS

- [ ] **Step 2: 跑本次 remediation 对应的 modularity 检查**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_admin_chains_pr123.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_admin_handlers_pr10_plan.py \
  tests/unit/test_crawler_admin_handlers_pr10_subscription.py \
  tests/unit/test_crawler_admin_handlers_pr10_run.py \
  tests/unit/test_crawler_admin_handlers_pr10_factory.py \
  tests/unit/test_crawler_runs_endpoints_pr2.py
```

Expected:
- PASS

- [ ] **Step 3: 更新旧 rollout plan 的勾选状态与 Checkpoint B 备注**

要求：
- 在 `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md` 中回填：
  - 本次 remediation 接管了哪些测试文件
  - modularity 拆分后的显式文件名
  - 当前已完成 `Checkpoint B remediation` 的说明

- [ ] **Step 4: 跑本地完整门禁，确认当前已知阻断不再出现**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails --mode local
```

Expected:
- PASS

- [ ] **Step 5: 重新执行 Checkpoint B 的 spec review 与 code quality review**

要求：
- 以当前 remediation spec / plan 和实现结果为范围
- 先做 spec review，再做 code quality review
- 任一 reviewer 提出 blocker，都必须回到对应任务修正

- [ ] **Step 6: 提交**

```bash
git add docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md
git commit -m "test(guardrails): 复验 wave1 checkpoint b 修复包"
```
