# Wave 2 Autopick And Typecheck Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `domain/tmdb_match/autopick.py` 的热点阻断逻辑改造成命名 gate 列表，同时建立 `pyright / mypy` 共享的 targeted strict scope，并按 `tg_bot/app -> share_resolver -> integrations` 的顺序分阶段收紧类型治理。

**Architecture:** 这份计划先锁 autopick 结构与行为不漂移，再建立 `tools/typecheck_targets.py` 和 baseline snapshot，最后按三阶段逐目录清债。类型治理不会追求全仓 strict，也不会让 `pyright` 和 `mypy` 完全同构；重点是共享 scope、一致 gate 和可回退的阶段闸口。

**Tech Stack:** Python 3.12, mypy, pyright, pytest, property tests, GitHub Actions YAML

---

**Parent Spec:** `docs/superpowers/specs/2026-04-23-wave2-autopick-typecheck-design.md`

**Machine Truth Source:** `tools/typecheck_targets.py`（本计划内新增）

**Environment Note:** 默认在 worktree 根目录执行；若当前 worktree 没有独立虚拟环境，统一使用仓库根的 `../../.venv/bin/python`。`pyright` 仍通过 `npm ci && npx pyright ...` 运行。

## Scope Check

- 本计划只覆盖：
  - `domain/tmdb_match/autopick.py` 的命名 gate 改造
  - `tools/typecheck_targets.py` 共享 strict scope
  - `pyrightconfig.json` / `pyproject.toml` / workflow 的 scope 对齐
  - 三阶段类型治理
- 本计划明确不包含：
  - application 层 autopick 与 domain autopick 合并
  - 全仓 strict
  - 为消告警而改业务语义
  - runtime policy registry 或 guardrail changed-file 实现

## File Map

- Modify: `domain/tmdb_match/autopick.py`
  - 把 `_should_block_share_flow_candidate()` 拆成命名 gate 列表，但保留 façade。
- Modify: `tests/unit/test_tmdb_autopick_structure_pr304.py`
- Modify: `tests/unit/test_tmdb_autopick_year_guard.py`
- Create: `tests/unit/test_tmdb_autopick_named_gates.py`
- Create: `tests/property/test_tmdb_autopick_gate_properties.py`
  - 锁 gate 命名、顺序和 trace。
- Create: `tools/typecheck_targets.py`
  - 统一 `TYPECHECK_STRICT_TARGETS`、phase gate、baseline snapshot helper。
- Create: `tests/unit/tools/test_typecheck_targets.py`
- Create: `tests/contract/test_typecheck_rollout_contract.py`
  - 锁 shared scope、workflow consumer、baseline freeze。
- Create: `tools/baselines/typecheck_tg_bot_app.txt`
- Create: `tools/baselines/typecheck_share_resolver.txt`
- Create: `tools/baselines/typecheck_integrations_runtime_config.txt`
- Create: `tools/baselines/typecheck_integrations_cloud115_cd2.txt`
- Create: `tools/baselines/typecheck_integrations_share115.txt`
- Create: `tools/baselines/typecheck_integrations_tmdb_match.txt`
  - 各阶段 baseline snapshot。
- Modify: `pyrightconfig.json`
- Modify: `pyproject.toml`
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
  - `pyright / mypy` scope 对齐。
- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
  - 阶段 1 真实问题文件（当前 mypy 直接命中）。
- Modify: `application/usecases/share_resolver/flow_types.py`
- Modify: `application/usecases/share_resolver/flow_explicit.py`
- Modify: `application/usecases/share_resolver/candidate_locking.py`
- Modify: `application/usecases/share_resolver/candidate_merge_parts.py`
- Modify: `application/usecases/share_resolver/scoring.py`
- Modify: `application/usecases/share_resolver/hints/hints_support.py`
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
  - 阶段 2 高杠杆问题文件（基于当前 mypy 实测）。
- Modify: `integrations/cloud115/runtime_config.py`
- Modify: `integrations/tmdb_match/runtime_config.py`
- Modify: `integrations/cd2_offline_flow.py`
- Modify: `integrations/cloud115/client.py`
- Modify: `integrations/tmdb_match/client.py`
- Modify: `integrations/tmdb_match/search.py`
- Modify: `integrations/share115/share115_client.py`
- Modify: `integrations/share115/share115_resolve_helpers.py`
  - 阶段 3 首批高杠杆问题文件（基于当前 mypy 实测）。

## Current Error Snapshot

当前 worktree 里实际跑到的 `mypy` 结果，可直接作为阶段拆分依据：

- `tg_bot/app`
  - `tg_bot/app/handlers_cloud115.py`
  - `tg_bot/app/dispatcher.py`
  - `tg_bot/app/dispatch_message.py`
- `application/usecases/share_resolver`
  - 44 个错误，集中在 `int()` / `float()` coercion、shape 漂移、`Literal[False]` / `type: ignore` 清理
- `integrations`
  - 73 个错误，集中在 `runtime_config`、`tmdb_match`、`cloud115`、`cd2`、`share115`

额外约束：

- 探索性命令 `PYTHONPATH=. ../../.venv/bin/python -m mypy tg_bot/app` 会继续把 `integrations/share115/*` 等 imports 链拉进结果集。
- 所以 rollout gate 不能直接裸跑目录命令，必须统一走 `python -m tools.typecheck_targets run-mypy <phase>` 这一层，由 registry runner 负责精确 scope、baseline 路径和 imports bleed 控制。

### Task 1: 先锁 autopick 的命名 gate 结构，防止“重构”偷改判定语义

**Files:**
- Modify: `domain/tmdb_match/autopick.py`
- Modify: `tests/unit/test_tmdb_autopick_structure_pr304.py`
- Modify: `tests/unit/test_tmdb_autopick_year_guard.py`
- Create: `tests/unit/test_tmdb_autopick_named_gates.py`
- Test: `tests/unit/test_tmdb_autopick_structure_pr304.py`
- Test: `tests/unit/test_tmdb_autopick_year_guard.py`
- Test: `tests/unit/test_tmdb_autopick_named_gates.py`
- Test: `tests/property/test_tmdb_autopick_gate_properties.py`

- [ ] **Step 1: 写失败测试，锁 named gate 列表、执行顺序和 façade 不变**

在 `tests/unit/test_tmdb_autopick_named_gates.py` 新建最小失败测试：

```python
def test_share_flow_blockers_are_split_into_named_gates() -> None:
    source = Path("domain/tmdb_match/autopick.py").read_text(encoding="utf-8")
    assert "count_mismatch_guard" in source
    assert "query_year_guard" in source
    assert "consensus_guard" in source
    assert "main_hint_guard" in source
    assert "media_type_guard" in source
    assert "ambiguity_guard" in source


def test_should_block_share_flow_candidate_uses_named_gate_sequence() -> None:
    func_source, _ = _get_function_source("_should_block_share_flow_candidate")
    assert "for gate in SHARE_FLOW_BLOCK_GATES" in func_source


def test_share_flow_block_gate_tuple_order_is_stable() -> None:
    source = Path("domain/tmdb_match/autopick.py").read_text(encoding="utf-8")
    tuple_source = source.split("SHARE_FLOW_BLOCK_GATES", 1)[1].split(")", 1)[0]
    assert tuple_source.index("count_mismatch_guard") < tuple_source.index("query_year_guard")
    assert tuple_source.index("query_year_guard") < tuple_source.index("consensus_guard")
    assert tuple_source.index("consensus_guard") < tuple_source.index("main_hint_guard")
    assert tuple_source.index("main_hint_guard") < tuple_source.index("media_type_guard")
    assert tuple_source.index("media_type_guard") < tuple_source.index("ambiguity_guard")


def test_share_flow_gate_trace_surface_exposes_stable_gate_names() -> None:
    trace = collect_share_flow_gate_trace(fake_share_flow, fake_profile)
    assert trace["evaluated_gates"]
    assert trace["evaluated_gates"][0] == "count_mismatch_guard"
    assert trace["blocked_by"] in {
        None,
        "count_mismatch_guard",
        "query_year_guard",
        "consensus_guard",
        "main_hint_guard",
        "media_type_guard",
        "ambiguity_guard",
    }
```

保留并强化原有结构测试：

```python
def test_should_auto_pick_façade_order_is_stable() -> None:
    func_source, _ = _get_function_source("should_auto_pick")
    assert func_source.index("profile = _build_query_profile(") < func_source.index("share_flow = _build_share_flow_signals(")
    assert func_source.index("share_flow = _build_share_flow_signals(") < func_source.index("if _should_block_share_flow_candidate(")
    assert func_source.index("if _should_block_share_flow_candidate(") < func_source.index("fast_path = _allow_share_flow_fast_path(")
    assert func_source.index("fast_path = _allow_share_flow_fast_path(") < func_source.index("base_pick = _allow_base_rules(")
    assert func_source.index("base_pick = _allow_base_rules(") < func_source.index("return _resolve_perfect_tie(")
```

新增 domain 侧 property tests：

```python
@given(...)
def test_named_gate_refactor_preserves_year_guard_truth_table(...) -> None:
    assert should_auto_pick(scores, ctx=ctx) is expected


@given(...)
def test_named_gate_refactor_preserves_count_mismatch_blocking(...) -> None:
    assert should_auto_pick(scores, ctx=ctx) is False
```

trace 契约补充：

- `autopick` 重构后必须提供稳定 trace surface，用来回答“执行了哪些 gate、最终被哪个 gate 阻断”
- 推荐形态：
  - `collect_share_flow_gate_trace(...) -> {"evaluated_gates": [...], "blocked_by": ...}`
  - 或同等稳定的数据结构
- trace 里只允许暴露稳定 gate name / blocked_by 结果，不允许把临时日志文案、动态字符串拼进 contract

- [ ] **Step 2: 跑 domain autopick 回归，确认现在还没拆成命名 gate**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/test_tmdb_autopick_structure_pr304.py \
  tests/unit/test_tmdb_autopick_year_guard.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/property/test_tmdb_autopick_gate_properties.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，把 `_should_block_share_flow_candidate()` 改成命名 gate 列表**

目标形态参考：

```python
ShareFlowGate = Callable[[ShareFlowSignals, QueryProfile], bool]


def count_mismatch_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    return share_flow.count_mismatch and (share_flow.best < 0.92 or share_flow.best_cov < 0.80)


SHARE_FLOW_BLOCK_GATES: tuple[ShareFlowGate, ...] = (
    count_mismatch_guard,
    query_year_guard,
    consensus_guard,
    main_hint_guard,
    media_type_guard,
    ambiguity_guard,
)


def _should_block_share_flow_candidate(...):
    if not share_flow:
        return False
    for gate in SHARE_FLOW_BLOCK_GATES:
        if gate(share_flow, profile):
            return True
    return False
```

要求：

- `should_auto_pick` façade 名称和顺序不变
- 阈值常量不偷改
- 如需 trace，只加稳定 gate name，不重写判定逻辑

- [ ] **Step 4: 复跑 domain autopick 回归**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/test_tmdb_autopick_structure_pr304.py \
  tests/unit/test_tmdb_autopick_year_guard.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/property/test_tmdb_autopick_gate_properties.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 autopick named gates**

```bash
git add \
  domain/tmdb_match/autopick.py \
  tests/unit/test_tmdb_autopick_structure_pr304.py \
  tests/unit/test_tmdb_autopick_year_guard.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/property/test_tmdb_autopick_gate_properties.py
git commit -m "refactor(tmdb): 收口 autopick 命名 gate"
```

### Task 2: 建立 `pyright / mypy` 共享 strict scope、baseline snapshot 和 contract

**Files:**
- Create: `tools/typecheck_targets.py`
- Create: `tests/unit/tools/test_typecheck_targets.py`
- Create: `tests/contract/test_typecheck_rollout_contract.py`
- Create: `tools/baselines/typecheck_tg_bot_app.txt`
- Create: `tools/baselines/typecheck_share_resolver.txt`
- Create: `tools/baselines/typecheck_integrations_runtime_config.txt`
- Create: `tools/baselines/typecheck_integrations_cloud115_cd2.txt`
- Create: `tools/baselines/typecheck_integrations_share115.txt`
- Create: `tools/baselines/typecheck_integrations_tmdb_match.txt`
- Modify: `pyrightconfig.json`
- Modify: `pyproject.toml`
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
- Test: `tests/unit/tools/test_typecheck_targets.py`
- Test: `tests/contract/test_typecheck_rollout_contract.py`

- [ ] **Step 1: 写失败测试，锁 shared scope 和 baseline freeze**

在 `tests/unit/tools/test_typecheck_targets.py` 写：

```python
def test_typecheck_targets_declares_three_phases() -> None:
    assert typecheck_targets.TYPECHECK_STRICT_TARGETS["phase1"] == ("tg_bot/app",)
    assert typecheck_targets.TYPECHECK_STRICT_TARGETS["phase2"] == ("application/usecases/share_resolver",)
    assert typecheck_targets.phase3_cluster_names() == (
        "runtime_config",
        "cloud115_cd2",
        "share115",
        "tmdb_match",
    )


def test_typecheck_targets_exposes_pyright_and_mypy_views_from_same_scope() -> None:
    assert typecheck_targets.pyright_paths("phase1") == ("tg_bot/app",)
    assert typecheck_targets.mypy_paths("phase1") == ("tg_bot/app",)


def test_build_pyright_plan_uses_targeted_strict_contract() -> None:
    plan = typecheck_targets.build_pyright_plan("phase1")
    assert plan["paths"] == ["tg_bot/app"]
    assert plan["typeCheckingMode"] == "strict"
    assert plan["scope_only"] is True


def test_phase3_clusters_map_to_explicit_paths() -> None:
    assert typecheck_targets.phase3_paths("runtime_config") == (
        "integrations/cloud115/runtime_config.py",
        "integrations/tmdb_match/runtime_config.py",
    )


def test_mypy_runner_contract_freezes_import_bleed_guard() -> None:
    command = typecheck_targets.build_mypy_command("phase1")
    assert "--follow-imports=silent" in command


def test_baseline_paths_and_snapshot_format_are_stable() -> None:
    assert typecheck_targets.baseline_path("phase1") == Path("tools/baselines/typecheck_tg_bot_app.txt")
    assert typecheck_targets.baseline_path("phase2") == Path("tools/baselines/typecheck_share_resolver.txt")
    assert typecheck_targets.baseline_path("phase3", cluster="runtime_config") == Path(
        "tools/baselines/typecheck_integrations_runtime_config.txt"
    )
    payload = typecheck_targets.snapshot_payload(
        "phase1",
        diagnostics=[
            {"path": "tg_bot/app/dispatch_message.py", "line": 600, "code": "arg-type", "message": "bad int coercion"},
        ],
    )
    assert payload == {
        "phase": "phase1",
        "cluster": None,
        "scope": ["tg_bot/app"],
        "fingerprints": [
            {
                "path": "tg_bot/app/dispatch_message.py",
                "code": "arg-type",
                "message": "bad int coercion",
            }
        ],
    }


def test_snapshot_payload_sorts_and_dedupes_fingerprints() -> None:
    payload = typecheck_targets.snapshot_payload(
        "phase1",
        diagnostics=[
            {"path": "tg_bot/app/dispatcher.py", "line": 363, "code": "arg-type", "message": "wrong key"},
            {"path": "tg_bot/app/dispatch_message.py", "line": 600, "code": "arg-type", "message": "bad int coercion"},
            {"path": "tg_bot/app/dispatcher.py", "line": 999, "code": "arg-type", "message": "wrong key"},
        ],
    )
    assert payload["fingerprints"] == [
        {"path": "tg_bot/app/dispatch_message.py", "code": "arg-type", "message": "bad int coercion"},
        {"path": "tg_bot/app/dispatcher.py", "code": "arg-type", "message": "wrong key"},
    ]


def test_compare_against_baseline_reports_added_fingerprints() -> None:
    diff = typecheck_targets.compare_against_baseline(
        baseline_payload={
            "phase": "phase1",
            "cluster": None,
            "scope": ["tg_bot/app"],
            "fingerprints": [
                {"path": "tg_bot/app/dispatch_message.py", "code": "arg-type", "message": "bad int coercion"},
            ],
        },
        current_payload={
            "phase": "phase1",
            "cluster": None,
            "scope": ["tg_bot/app"],
            "fingerprints": [
                {"path": "tg_bot/app/dispatch_message.py", "code": "arg-type", "message": "bad int coercion"},
                {"path": "tg_bot/app/dispatcher.py", "code": "arg-type", "message": "wrong key"},
            ],
        },
    )
    assert diff["added"] == [
        {"path": "tg_bot/app/dispatcher.py", "code": "arg-type", "message": "wrong key"},
    ]
    assert diff["removed"] == []
```

在 `tests/contract/test_typecheck_rollout_contract.py` 写：

```python
def test_all_workflows_use_shared_typecheck_runner_contract() -> None:
    for workflow_path in (
        ".github/workflows/ci.yml",
        ".github/workflows/ci-full.yml",
        ".github/workflows/ci-nightly.yml",
    ):
        rendered = json.dumps(_load_yaml(Path(workflow_path)))
        assert "python -m tools.typecheck_targets run-pyright phase1" in rendered


def test_phase1_runner_contract_keeps_scope_boundary_stable() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.typecheck_targets",
            "run-mypy",
            "phase1",
            "--report-json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(result.stdout)
    assert payload["phase"] == "phase1"
    assert payload["scope"] == ["tg_bot/app"]
    assert all(path.startswith("tg_bot/app/") for path in payload["reported_paths"])


def test_typecheck_baseline_registry_declares_paths_for_each_phase() -> None:
    assert typecheck_targets.baseline_path("phase1") == Path("tools/baselines/typecheck_tg_bot_app.txt")
    assert typecheck_targets.baseline_path("phase2") == Path("tools/baselines/typecheck_share_resolver.txt")
    assert typecheck_targets.baseline_path("phase3", cluster="runtime_config") == Path(
        "tools/baselines/typecheck_integrations_runtime_config.txt"
    )
```

- [ ] **Step 2: 跑 unit + contract，确认 shared scope 现在还不存在**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，建立 `tools/typecheck_targets.py` 和 workflow consumer**

目标行为：

- `tools/typecheck_targets.py` 提供：
  - `TYPECHECK_STRICT_TARGETS`
  - `PHASE3_CLUSTER_TARGETS`
  - `promoted_phase3_clusters(lane)`
  - `build_pyright_plan(phase, *, cluster=None)`
  - `pyright_paths(phase)`
  - `mypy_paths(phase)`
  - `baseline_path(phase)`
  - `compare_against_baseline(...)`
  - `emit-targets` CLI
  - `run-mypy <phase>` CLI
  - `run-pyright <phase>` CLI
  - `check-baseline <phase>` CLI
  - `snapshot-baseline <phase>` CLI
- workflow 通过 registry 获取 phase scope，而不是把目录写死在 YAML
- `pyrightconfig.json` 保留配置入口，但不再承担 rollout scope 主源
- `run-mypy <phase>` 必须负责隔离 phase 外 imports 漂移；如果 runner 仍会把 `phase1` 扩到 `integrations/share115/*`，视为 Task 2 未完成
- `run-pyright <phase>` 不能只是复用当前宽松 `pyrightconfig.json`；必须通过 `build_pyright_plan(...)` 落成 targeted strict contract：
  - 只检查当前 phase / cluster scope 内文件
  - 对该 scope 使用 `strict` 级别或等价的明确严格诊断集
  - 继承 repo 级 exclude / stubPath，但 scope 外 diagnostics 不参与当前 phase 结果
- `phase3` 必须按 cluster 暴露 machine-readable scope；不允许再用单个 `("integrations",)` 把整目录打包成一个阶段
- `mypy_paths(phase)` 只表达 owner scope；真正执行入口统一收口到 CLI runner，不允许 workflow 或 README 再手写裸目录命令
- `check-baseline <phase>` 必须读取已提交 baseline，比较当前 fingerprint；新增 fingerprint 直接失败，净减少或持平才允许继续
- `snapshot-baseline` 必须写稳定 JSON fingerprint，而不是直接落盘原始 `mypy` 文本；fingerprint 只允许包含 `path / code / message`，避免单纯行号漂移制造假增量
- fingerprint 必须按 `path / code / message` 做 canonical sort + dedupe；否则 baseline freeze 仍会被输出顺序抖动打穿

目标骨架参考：

```python
TYPECHECK_STRICT_TARGETS = {
    "phase1": ("tg_bot/app",),
    "phase2": ("application/usecases/share_resolver",),
}

PHASE3_CLUSTER_TARGETS = {
    "runtime_config": (
        "integrations/cloud115/runtime_config.py",
        "integrations/tmdb_match/runtime_config.py",
    ),
    "cloud115_cd2": (
        "integrations/cloud115/client.py",
        "integrations/cd2_offline_flow.py",
    ),
    "share115": (
        "integrations/share115/share115_client.py",
        "integrations/share115/share115_resolve_helpers.py",
    ),
    "tmdb_match": (
        "integrations/tmdb_match/client.py",
        "integrations/tmdb_match/search.py",
    ),
}


def baseline_path(phase: str, *, cluster: str | None = None) -> Path:
    ...


def snapshot_payload(phase: str, diagnostics: Sequence[dict[str, Any]], *, cluster: str | None = None) -> dict[str, Any]:
    return {
        "phase": phase,
        "cluster": cluster,
        "scope": list(scope_for(phase, cluster=cluster)),
        "fingerprints": [
            {"path": path, "code": code, "message": message}
            for path, code, message in normalize_diagnostics(diagnostics)
        ],
    }


def build_pyright_plan(phase: str, *, cluster: str | None = None) -> dict[str, Any]:
    return {
        "paths": list(scope_for(phase, cluster=cluster)),
        "typeCheckingMode": "strict",
        "scope_only": True,
    }
```

- [ ] **Step 4: 先导出第一版 baseline snapshot，再验证 contract / freeze 通路**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase1
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster tmdb_match
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase1
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster tmdb_match
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py
```

Expected:
- PASS
- 初版 baseline 文件被 materialize
- `check-baseline` 能在“当前输出 == 刚生成 baseline”时通过，证明 freeze 通路已接好

- [ ] **Step 5: 提交 typecheck registry 基础设施**

```bash
git add \
  tools/typecheck_targets.py \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py \
  tools/baselines/typecheck_tg_bot_app.txt \
  tools/baselines/typecheck_share_resolver.txt \
  tools/baselines/typecheck_integrations_runtime_config.txt \
  tools/baselines/typecheck_integrations_cloud115_cd2.txt \
  tools/baselines/typecheck_integrations_share115.txt \
  tools/baselines/typecheck_integrations_tmdb_match.txt \
  pyrightconfig.json \
  pyproject.toml \
  .github/workflows/ci.yml \
  .github/workflows/ci-full.yml \
  .github/workflows/ci-nightly.yml
git commit -m "ci(typecheck): 建立共享 strict scope 基础设施"
```

### Task 3: 阶段 1 先清 `tg_bot/app`，只碰真实报错文件

**Files:**
- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tools/baselines/typecheck_tg_bot_app.txt`
- Test: `tests/contract/test_typecheck_rollout_contract.py`

- [ ] **Step 1: 先复现当前阶段 1 报错**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase1
```

Expected:
- FAIL
- 当前已知至少命中：
  - `tg_bot/app/handlers_cloud115.py:282`
  - `tg_bot/app/dispatcher.py:363`
  - `tg_bot/app/dispatch_message.py:600`
- 不应再把 `integrations/share115/*` 带进 phase1 结果；如果带进来了，先回 Task 2 修 runner scope

- [ ] **Step 2: 写最小修复，只改真实报错文件**

修复方向：

- `handlers_cloud115.py`
  - 清掉重复定义的 `error_code`
- `dispatcher.py`
  - 在 `dict.get(...)` 前收紧 key 类型
- `dispatch_message.py`
  - 对 `int(value)` 入口补显式 `None` guard / coercion helper

示例方向：

```python
raw_message_id = payload.get("message_id")
message_id = int(raw_message_id) if raw_message_id is not None else 0
```

- [ ] **Step 3: 重跑 phase1 mypy + pyright**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase1
npm ci
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-pyright phase1
```

Expected:
- `mypy` PASS
- `run-pyright phase1` 必须 `exit code = 0`

- [ ] **Step 4: 刷新 phase1 baseline，并确认只减不增**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase1
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase1
PYTHONPATH=. ../../.venv/bin/python -m pytest -q tests/contract/test_typecheck_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交阶段 1**

```bash
git add \
  tg_bot/app/handlers_cloud115.py \
  tg_bot/app/dispatcher.py \
  tg_bot/app/dispatch_message.py \
  tools/baselines/typecheck_tg_bot_app.txt
git commit -m "fix(typecheck): 清理 tg_bot app 第一阶段告警"
```

### Task 4: 阶段 2 清 `share_resolver` 的 shape / coercion / ignore 漂移

**Files:**
- Modify: `application/usecases/share_resolver/flow_types.py`
- Modify: `application/usecases/share_resolver/flow_explicit.py`
- Modify: `application/usecases/share_resolver/candidate_locking.py`
- Modify: `application/usecases/share_resolver/candidate_merge_parts.py`
- Modify: `application/usecases/share_resolver/scoring.py`
- Modify: `application/usecases/share_resolver/hints/hints_support.py`
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `application/usecases/share_resolver/retry.py`
- Modify: `tools/baselines/typecheck_share_resolver.txt`
- Modify: `tests/contract/test_typecheck_rollout_contract.py`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`

- [ ] **Step 1: 先复现阶段 2 报错，并按类别分桶**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase2
```

Expected:
- FAIL
- 当前已知 44 个错误，主要分三桶：
  - `int()` / `float()` 对 `Any | None` 的粗暴 coercion
  - `dict[str, Any]` shape 漂移
  - `type: ignore` / `Literal[False]` / variance 杂项

- [ ] **Step 2: 先做最小修复，只收 shape / coercion 高杠杆文件**

优先顺序：

1. `flow_types.py`
2. `flow_explicit.py`
3. `candidate_locking.py`
4. `candidate_merge_parts.py`
5. `scoring.py`
6. `tmdb_lookup_parts.py`
7. `hints/hints_support.py`
8. `retry.py`

规则：

- 优先引入显式 helper / typed local variable
- 不为了过检查改业务分支
- 删除无效 `type: ignore`

- [ ] **Step 3: 重跑阶段 2 mypy，并把 phase2 workflow consumer 晋级到 shared contract**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase2
npm ci
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-pyright phase2
```

Expected:
- `mypy` PASS 或显著下降到只剩低风险尾项；若未清零，不允许带着新增历史债晋级
- `pyright phase2` 至少在本地站稳；若本地仍失败或新增 phase2 范围外告警，不允许把 `ci-full.yml` / `ci-nightly.yml` 晋级到 phase2，先保留原 lane 并记录尾项

同时更新：

- `tests/contract/test_typecheck_rollout_contract.py`
  - 锁 `ci-full.yml` / `ci-nightly.yml` 已切到 `run-pyright phase2`，不允许 workflow 还停在 phase1
- `.github/workflows/ci-full.yml` / `.github/workflows/ci-nightly.yml`
  - 改为消费 `python -m tools.typecheck_targets run-pyright phase2`
  - 如保留 phase1，也必须通过 registry 声明“phase1 + phase2”双跑，不允许 YAML 手写裸目录

- [ ] **Step 4: 刷新 phase2 baseline，并验证 shared scope contract**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase2
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_typecheck_rollout_contract.py \
  tests/unit/tools/test_typecheck_targets.py
```

Expected:
- PASS

- [ ] **Step 5: 提交阶段 2**

```bash
git add \
  application/usecases/share_resolver/flow_types.py \
  application/usecases/share_resolver/flow_explicit.py \
  application/usecases/share_resolver/candidate_locking.py \
  application/usecases/share_resolver/candidate_merge_parts.py \
  application/usecases/share_resolver/scoring.py \
  application/usecases/share_resolver/hints/hints_support.py \
  application/usecases/share_resolver/tmdb_lookup_parts.py \
  application/usecases/share_resolver/retry.py \
  tools/baselines/typecheck_share_resolver.txt \
  tests/contract/test_typecheck_rollout_contract.py \
  .github/workflows/ci-full.yml \
  .github/workflows/ci-nightly.yml
git commit -m "fix(typecheck): 收紧 share resolver 第二阶段范围"
```

### Task 5: 阶段 3 分簇清 `integrations`，先收 runtime config / cloud115 / share115 / tmdb_match

**Files:**
- Modify: `integrations/cloud115/runtime_config.py`
- Modify: `integrations/tmdb_match/runtime_config.py`
- Modify: `integrations/cd2_offline_flow.py`
- Modify: `integrations/cloud115/client.py`
- Modify: `integrations/tmdb_match/client.py`
- Modify: `integrations/tmdb_match/search.py`
- Modify: `integrations/share115/share115_client.py`
- Modify: `integrations/share115/share115_resolve_helpers.py`
- Modify: `tools/baselines/typecheck_integrations_runtime_config.txt`
- Modify: `tools/baselines/typecheck_integrations_cloud115_cd2.txt`
- Modify: `tools/baselines/typecheck_integrations_share115.txt`
- Modify: `tools/baselines/typecheck_integrations_tmdb_match.txt`
- Modify: `tests/contract/test_typecheck_rollout_contract.py`
- Modify: `.github/workflows/ci-nightly.yml`

- [ ] **Step 1: 先写失败 contract，再复现阶段 3 各 cluster 报错**

在 `tests/contract/test_typecheck_rollout_contract.py` 追加：

```python
def test_nightly_workflow_promotes_completed_phase3_clusters_from_registry() -> None:
    promoted = typecheck_targets.promoted_phase3_clusters("nightly")
    rendered = json.dumps(_load_yaml(Path(".github/workflows/ci-nightly.yml")))
    assert promoted
    for cluster in promoted:
        assert f"python -m tools.typecheck_targets run-pyright phase3 --cluster {cluster}" in rendered
```

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_typecheck_rollout_contract.py
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster tmdb_match
```

Expected:
- FAIL
- 当前已知 73 个错误，先按以下簇拆：
  - `runtime_config`：`integrations/cloud115/runtime_config.py`、`integrations/tmdb_match/runtime_config.py`
  - `cloud115 / cd2`
  - `tmdb_match`
  - `share115`

- [ ] **Step 2: 先修最小高杠杆簇**

优先顺序：

1. `runtime_config` 的 tuple shape
2. `cloud115/client.py` / `cd2_offline_flow.py` 的赋值与无效 ignore
3. `share115/share115_client.py` / `share115_resolve_helpers.py` 的 logger / coercion
4. `tmdb_match/client.py` / `search.py` 的 coercion 和 helper 签名

规则：

- 每修完一簇就重跑一次该簇最小命令
- 发现某簇噪音过高时，先停回 non-blocking，不要硬冲全清零

- [ ] **Step 3: 重跑阶段 3 mypy + pyright**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-pyright phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-pyright phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-pyright phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-mypy phase3 --cluster tmdb_match
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets run-pyright phase3 --cluster tmdb_match
```

Expected:
- `mypy` 至少明显下降；若仍有尾项，必须记录在 phase3 baseline，不允许无记录漂移
- 对每个准备晋级到 nightly 的 cluster，`run-pyright phase3 --cluster <name>` 必须 `exit code = 0`；若仍非零或出现 shared scope 外 diagnostics，该 cluster 不得晋级
- `ci-nightly.yml` 必须通过 registry consumer 只纳入“已完成”的 cluster；contract 要能证明 workflow 跟随 `promoted_phase3_clusters("nightly")` 变化，而不是把 4 个 cluster 写死

- [ ] **Step 4: 刷新 phase3 cluster baseline，并做最终 scope 一致性回归**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets check-baseline phase3 --cluster tmdb_match
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster runtime_config
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster cloud115_cd2
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster share115
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets snapshot-baseline phase3 --cluster tmdb_match
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py \
  tests/unit/test_tmdb_autopick_structure_pr304.py \
  tests/unit/test_tmdb_autopick_named_gates.py
```

Expected:
- PASS

- [ ] **Step 5: 提交阶段 3 与最终 gate**

```bash
git add \
  integrations/cloud115/runtime_config.py \
  integrations/tmdb_match/runtime_config.py \
  integrations/cd2_offline_flow.py \
  integrations/cloud115/client.py \
  integrations/tmdb_match/client.py \
  integrations/tmdb_match/search.py \
  integrations/share115/share115_client.py \
  integrations/share115/share115_resolve_helpers.py \
  tools/baselines/typecheck_integrations_runtime_config.txt \
  tools/baselines/typecheck_integrations_cloud115_cd2.txt \
  tools/baselines/typecheck_integrations_share115.txt \
  tools/baselines/typecheck_integrations_tmdb_match.txt \
  tests/contract/test_typecheck_rollout_contract.py \
  .github/workflows/ci-nightly.yml
git commit -m "fix(typecheck): 推进 integrations 第三阶段治理"
```
