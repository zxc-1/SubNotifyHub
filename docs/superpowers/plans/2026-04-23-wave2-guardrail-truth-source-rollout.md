# Wave 2 Guardrail Truth Source Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 guardrail changed-file 分类、strict hotspot 共享配置和 active docs surface 统一收口到 `tools/guardrail_targets.py`，让 `CI / pre-commit / contract / docs` 不再各自维护手抄副本。

**Architecture:** 这份计划只处理 guardrail changed-file 分类域，不碰 runtime policy registry 或 typecheck registry 的具体实现。执行顺序固定为“先锁 registry shape 和 precedence，再把 `ci.yml` 切到 CLI + shadow compare，最后瘦身 docs / contract 的消费者职责”，避免一上来就把 live gate 改炸。

**Tech Stack:** Python 3.12, pytest, GitHub Actions YAML, pre-commit, Markdown docs

---

**Parent Spec:** `docs/superpowers/specs/2026-04-23-wave2-guardrail-truth-source-design.md`

**Machine Truth Source:** `tools/guardrail_targets.py`

**Environment Note:** 默认在 worktree 根目录执行；若当前 worktree 没有独立虚拟环境，统一使用仓库根的 `../../.venv/bin/python`。

## Scope Check

- 本计划只覆盖 `guardrail changed-file classification domain`：
  - `STRICT_HOTSPOT_PATHS`
  - `GUARDRAIL_TRUTH_SOURCE_SURFACES`
  - `ACTIVE_GUARDRAIL_DOC_MARKERS`
  - `CLASSIFICATION_SURFACE_PRECEDENCE`
- 本计划会触碰的 live consumer 只有：
  - `tools/guardrail_targets.py`
  - `.github/workflows/ci.yml`
  - `tests/unit/tools/test_guardrail_targets.py`
  - `tests/contract/test_governance_guardrails_contract.py`
  - `tests/contract/test_engineering_guardrails_rollout_contract.py`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `docs/GOVERNANCE_LEDGER.md`
- 本计划明确不包含：
  - `tools/runtime_policy_targets.py`
  - `tools/typecheck_targets.py`
  - broad-exception baseline 条目增删
  - strict hotspot bundle 的业务路径调整
  - 新建 YAML 主源或独立配置目录

## File Map

- Modify: `tools/guardrail_targets.py`
  - 升级为统一 registry + `classify-changes` CLI adapter。
- Create: `tests/contract/test_guardrail_truth_source_rollout_contract.py`
  - 新增 Wave 2 专用 contract，锁 registry shape、surface precedence 和 consumer 边界。
- Modify: `tests/unit/tools/test_guardrail_targets.py`
  - 为 `classify_changes()`、`classify-changes` CLI 和 precedence 增加 unit coverage。
- Modify: `tests/contract/test_governance_guardrails_contract.py`
  - 从“多面手抄同步”转向“统一 registry 被 live consumer 使用”。
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
  - 更新 docs / workflow 对 guardrail truth source 的 contract 口径。
- Modify: `.github/workflows/ci.yml`
  - 把 `changes` job 切到 `python -m tools.guardrail_targets classify-changes`，保留 shadow compare 过渡。
- Verify only: `.pre-commit-config.yaml`
  - 继续消费 `tools.guardrail_targets`；这一轮只验证，不另起新 hook。
- Modify: `docs/CI_LAYERED_STRATEGY.md`
  - 改成“解释分类规则与回退策略”，不再充当配置副本。
- Modify: `docs/GOVERNANCE_LEDGER.md`
  - 只保留 active gate、例外、累积验证规则和 truth-source ownership。

### Task 1: 先锁 registry shape、surface precedence 和 CLI 入口

**Files:**
- Modify: `tools/guardrail_targets.py`
- Modify: `tests/unit/tools/test_guardrail_targets.py`
- Create: `tests/contract/test_guardrail_truth_source_rollout_contract.py`
- Test: `tests/unit/tools/test_guardrail_targets.py`
- Test: `tests/contract/test_guardrail_truth_source_rollout_contract.py`

- [ ] **Step 1: 写失败测试，先把 registry shape 和 precedence 钉死**

在 `tests/unit/tools/test_guardrail_targets.py` 追加最小失败用例，至少覆盖：

```python
def test_classification_surface_precedence_is_ordered_and_explicit() -> None:
    assert guardrail_targets.CLASSIFICATION_SURFACE_PRECEDENCE == (
        "workflow_surface",
        "pre_commit_surface",
        "guardrail_script_surface",
        "baseline_surface",
        "contract_surface",
        "active_guardrail_docs_surface",
    )


def test_classify_changes_promotes_active_docs_only_when_marker_changes() -> None:
    result = guardrail_targets.classify_changes(
        ["docs/GOVERNANCE_LEDGER.md"],
        read_patch=lambda _path: "+## 当前工程门禁分类词表与累积验证\n",
    )
    assert result["docs_only"] is False
    assert result["active_guardrail_docs_surface"] is True
    assert result["guardrail_truth_sources"] is True


def test_classify_changes_keeps_plain_docs_change_outside_truth_source_surface() -> None:
    result = guardrail_targets.classify_changes(
        ["docs/GOVERNANCE_LEDGER.md"],
        read_patch=lambda _path: "+这是一段普通补充说明\n",
    )
    assert result["docs_only"] is True
    assert result["active_guardrail_docs_surface"] is False
    assert result["guardrail_truth_sources"] is False
```

在 `tests/contract/test_guardrail_truth_source_rollout_contract.py` 新建 contract，锁住两个高风险约束：

```python
def test_guardrail_targets_module_owns_only_guardrail_classification_domain() -> None:
    source = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")
    assert "CLASSIFICATION_SURFACE_PRECEDENCE" in source
    assert "ACTIVE_GUARDRAIL_DOC_MARKERS" in source
    assert "TYPECHECK_STRICT_TARGETS" not in source
    assert "handling_semantics" not in source


def test_guardrail_registry_does_not_embed_contract_test_file_allowlist() -> None:
    source = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")
    assert "CONTRACT_GUARDRAIL_TESTS" not in source
    assert "test_governance_guardrails_contract.py" not in source


def test_guardrail_targets_cli_contract_covers_ci_cutover_inputs() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "pull_request",
            "--changed-path",
            ".github/workflows/ci.yml",
            "--format",
            "json",
            "--include-reasons",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["flags"]["workflow_surface"] is True
    assert payload["reasons"]["workflow_surface"] == [".github/workflows/ci.yml"]


def test_guardrail_targets_cli_can_write_github_output_file(tmp_path: Path) -> None:
    output_file = tmp_path / "gh.out"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.guardrail_targets",
            "classify-changes",
            "--event-name",
            "pull_request",
            "--changed-path",
            ".github/workflows/ci.yml",
            "--write-github-output",
            str(output_file),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    text = output_file.read_text(encoding="utf-8")
    assert "workflow_surface=true" in text
```

- [ ] **Step 2: 跑测试确认现在先红**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_guardrail_targets.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py
```

Expected:
- FAIL
- 至少有一条失败明确指出 `classify_changes()` / `CLASSIFICATION_SURFACE_PRECEDENCE` / 新 contract 文件尚未实现

- [ ] **Step 3: 做最小实现，把 `tools/guardrail_targets.py` 升级成 registry + classify API**

实现要点：

- 保留现有 `STRICT_HOTSPOT_PATHS`、`check-modularity`、`pre-commit-check-modularity`
- 新增：
  - `GUARDRAIL_TRUTH_SOURCE_SURFACES`
  - `ACTIVE_GUARDRAIL_DOC_MARKERS`
  - `CLASSIFICATION_SURFACE_PRECEDENCE`
  - `DOC_ONLY_PATTERNS`
  - `classify_changes(paths, *, read_patch)` 纯函数
  - `classify-changes` CLI
- `classify-changes` CLI 必须额外支持显式 `--changed-path` 输入模式，供 unit/contract 直接走 `python -m tools.guardrail_targets classify-changes ...` 验证可执行链路，而不是靠 git diff 环境碰运气
- `classify-changes` CLI 需要自己承接 `merge_group / empty diff` 的保守短路，不允许把分类兜底逻辑继续散落在 workflow shell
- `classify-changes --format json` 必须输出稳定序列化结果；开启 `--include-reasons` 时要把命中的 path / marker / docs-only 判定依据带出来，供 shadow compare 漂移定位
- 纯函数必须只做“累积 surface + 固定 precedence”，不允许再写“挑一个主标签拍板”的分支

最小目标形态参考：

```python
CLASSIFICATION_SURFACE_PRECEDENCE = (
    "workflow_surface",
    "pre_commit_surface",
    "guardrail_script_surface",
    "baseline_surface",
    "contract_surface",
    "active_guardrail_docs_surface",
)


def classify_changes(paths: Sequence[str], *, read_patch: Callable[[str], str]) -> dict[str, bool]:
    result = _empty_outputs()
    for path in paths:
        _accumulate_docs_only(result, path)
        _accumulate_machine_surfaces(result, path)
        _accumulate_active_doc_markers(result, path, read_patch=read_patch)
    return result
```

- [ ] **Step 4: 复跑 unit + contract，确认 registry shape 已经站稳**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_guardrail_targets.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 registry / CLI 骨架**

```bash
git add \
  tools/guardrail_targets.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py
git commit -m "feat(governance): 收口 guardrail truth source registry"
```

### Task 2: 把 `ci.yml` changed-file detect 切到 CLI，并保留 shadow compare 过渡

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Test: `tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py`

- [ ] **Step 1: 写失败 contract，锁 PR Gate 必须改为调用 `classify-changes` CLI**

在 `tests/contract/test_governance_guardrails_contract.py` 与 `tests/contract/test_engineering_guardrails_rollout_contract.py` 中追加断言：

```python
def test_ci_detect_step_uses_guardrail_targets_classify_changes_cli() -> None:
    result, outputs = _run_detect_step_for_changed_files(
        {
            ".github/workflows/ci.yml": ("name: old\n", "name: new\n"),
        }
    )
    shadow_record = _extract_cli_shadow_compare_record(result.stdout + result.stderr)
    assert result.returncode == 0
    assert outputs["workflow_surface"] == "true"
    assert outputs["guardrail_truth_sources"] == "true"
    assert shadow_record["output_source"] == "classify-changes"
    assert shadow_record["formal_output_writer"] == "classify-changes --write-github-output"
    assert str(shadow_record["flags"]["workflow_surface"]).lower() == outputs["workflow_surface"]
    assert str(shadow_record["flags"]["guardrail_truth_sources"]).lower() == outputs["guardrail_truth_sources"]


def test_ci_detect_step_keeps_shadow_compare_before_cutover() -> None:
    result, outputs = _run_detect_step_for_changed_files(
        {
            "docs/CI_LAYERED_STRATEGY.md": (
                "旧文档\n",
                "旧文档\n## 当前工程门禁分类词表与累积验证\n",
            ),
        }
    )
    shadow_record = _extract_cli_shadow_compare_record(result.stdout + result.stderr)
    assert result.returncode in (0, 1)
    assert outputs["guardrail_truth_sources"] == "true"
    assert shadow_record["formal_output_writer"] == "classify-changes --write-github-output"
    assert "flags" in shadow_record
    assert "reasons" in shadow_record


def test_ci_detect_step_does_not_hand_write_formal_outputs_in_shell() -> None:
    workflow_text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    detect_script = _extract_changes_job_detect_script(workflow_text)
    assert '--write-github-output "$GITHUB_OUTPUT"' in detect_script
    assert 'echo "workflow_surface=' not in detect_script
    assert 'echo "guardrail_truth_sources=' not in detect_script


def test_pr_gate_contract_step_includes_truth_source_rollout_contract() -> None:
    workflow_text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "tests/contract/test_guardrail_truth_source_rollout_contract.py" in workflow_text
```

- [ ] **Step 2: 跑 contract，确认 live workflow 现在还没切过去**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- FAIL
- 报错应明确指出 `ci.yml` 仍是 shell case 检测，尚未通过 CLI 输出

- [ ] **Step 3: 修改 `ci.yml`，切到 `classify-changes` 并保留 shadow compare**

目标行为：

- workflow 只负责 checkout、计算 `base_sha / head_sha`、调用 CLI 和搬运输出
- `merge_group` 与空 diff 的保守短路必须由 `classify-changes` CLI 自己处理
- 正常 PR diff 改为：
  1. 先算 `base_sha / head_sha`
  2. 调 `python -m tools.guardrail_targets classify-changes`
  3. 将 CLI 输出写入 `$GITHUB_OUTPUT`
  4. 在切主前保留 legacy shell 检测做一次 shadow compare
- `--format json --include-reasons` 返回的 JSON 必须是稳定序列化，可直接比较字符串；漂移时要能从输出里看出是 path / marker / docs-only 哪一面不一致
- 临时 `legacy_json` helper 也必须输出同一份稳定 JSON 形状；不允许拿未排序、字段不齐的旧串直接和新 CLI 结果硬比
- contract 复用现有 `_run_detect_step_for_changed_files()` E2E harness；如需补 stdout / shadow compare 观测，只允许在现有 harness 上最小扩展，不重新发明第二套 result model
- detect step 必须输出一份结构化 shadow compare 记录，至少带 `output_source / formal_output_writer / flags / reasons`，这样 contract 才能证明正式 `$GITHUB_OUTPUT` 写手就是 `classify-changes --write-github-output`，而不是 legacy shell 旁路跑了一份对照
- detect step 不允许再用 shell `echo "workflow_surface=..." >> "$GITHUB_OUTPUT"`、`echo "guardrail_truth_sources=..." >> "$GITHUB_OUTPUT"` 之类手写正式 outputs；shadow compare 只能做对照和漂移告警，不能兼任正式 output writer
- `Run contract guardrail tests (PR gate)` 必须显式纳入 `tests/contract/test_guardrail_truth_source_rollout_contract.py`，让 registry shape、CLI `--write-github-output` 和 docs consumer boundary 进入 live PR gate，而不是只留在手动回归命令里
- `tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py` 必须在同一轮改成面向 CLI detect surface 的 contract，或明确退役；不允许留着一套死盯旧 shell `_case_branch()` / inline marker 的断言在完整 contract suite 里埋雷
- 为了让临时 repo 能执行 `python -m tools.guardrail_targets classify-changes`，需要在现有 harness 里显式补一条：
  - 要么把 `tools/guardrail_targets.py` 复制进临时 repo
  - 要么在运行 detect script 时把 worktree 根挂到 `PYTHONPATH`
  - 二选一写死，不允许靠当前 shell 环境“碰巧能 import”过关

目标片段参考：

```bash
legacy_json="$(_legacy_detect_changes_for_shadow_compare)"
new_json="$(PYTHONPATH=. python -m tools.guardrail_targets classify-changes \
  --event-name "$GITHUB_EVENT_NAME" \
  --base-sha "$base_sha" \
  --head-sha "$head_sha" \
  --format json \
  --include-reasons)"

if [[ "$legacy_json" != "$new_json" ]]; then
  echo "shadow compare drift detected"
  echo "$legacy_json"
  echo "$new_json"
  exit 1
fi

PYTHONPATH=. python -m tools.guardrail_targets classify-changes \
  --event-name "$GITHUB_EVENT_NAME" \
  --base-sha "$base_sha" \
  --head-sha "$head_sha" \
  --write-github-output "$GITHUB_OUTPUT"
```

要求：

- 不允许删掉 `workflow_surface / pre_commit_surface / baseline_surface / contract_surface / active_guardrail_docs_surface`
- 不允许把 `guardrail_truth_sources` 退化成单标签裁决
- 不允许在 workflow 里重新手抄 `ACTIVE_GUARDRAIL_DOC_MARKERS`

- [ ] **Step 4: 复跑 contract，确认 workflow consumer 已对齐 registry**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 CI cutover**

```bash
git add \
  .github/workflows/ci.yml \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py
git commit -m "ci(governance): 切换 guardrail changed-file 分类入口"
```

### Task 3: 瘦身 docs 和 contract，明确“解释规则”与“消费 registry”的分工

**Files:**
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `tests/contract/test_guardrail_truth_source_rollout_contract.py`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Verify only: `.pre-commit-config.yaml`
- Test: `tests/contract/test_guardrail_truth_source_rollout_contract.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Test: `tests/contract/test_engineering_guardrails_rollout_contract.py`

- [ ] **Step 1: 写失败 contract，锁文档职责已经从“抄配置”降为“解释规则”**

在 `tests/contract/test_guardrail_truth_source_rollout_contract.py` 追加：

```python
def test_guardrail_docs_point_to_registry_and_precedence_instead_of_copying_config() -> None:
    docs = Path("docs/CI_LAYERED_STRATEGY.md").read_text(encoding="utf-8")
    ledger = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    text = docs + "\n" + ledger
    assert "tools/guardrail_targets.py" in text
    assert "CLASSIFICATION_SURFACE_PRECEDENCE" in text
    assert "回退" in text
    assert "owner" in text or "ownership" in text or "职责" in text
    assert "STRICT_HOTSPOT_PATHS = (" not in text
    assert "tests/contract/test_governance_guardrails_contract.py" not in text
    assert "tests/contract/test_hotspot_guardrails_phase2_contract.py" not in text
    assert "tests/contract/test_no_broad_exception_outside_boundaries.py" not in text
    assert "test_governance_guardrails_contract.py" not in text
    assert "test_hotspot_guardrails_phase2_contract.py" not in text
    assert "test_no_broad_exception_outside_boundaries.py" not in text
    assert re.search(r"\btest_[a-z0-9_]+_contract\.py\b", text) is None
    assert "services/crawler/usecases.py" not in text
    assert "integrations/cloud115/client.py" not in text
```

- [ ] **Step 2: 跑 contract，确认 docs 还没瘦到目标态**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_guardrail_truth_source_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 修改文档，只保留 active gate、累计验证规则、回滚策略和 ownership**

最小实现要求：

- `docs/CI_LAYERED_STRATEGY.md`
  - 保留 `PR Gate / Main Full / Nightly` 的职责说明
  - 保留 active docs surface 的受控 marker 解释
  - 明确 `tools/guardrail_targets.py` 是 changed-file classification truth source
  - 删除长期维护的完整路径 / 完整 step 副本
- `docs/GOVERNANCE_LEDGER.md`
  - 保留 active gate、例外审批、严格热点 bundle 的治理说明
  - 明确 runtime policy / typecheck scope 会落在并列的 `tools/*_targets.py`
  - 不再用 docs 承担 CI contract step 文件清单真相源
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
  - 从“docs 必须手抄 phase2 hotspot 路径副本”改成“docs 必须说明 strict hotspot registry ownership、active gate 和 fallback 策略”
- `tests/contract/test_governance_guardrails_contract.py`
  - 从“docs 必须手抄全量 hotspot / contract 路径事实”改成“docs 必须说明 registry ownership、active gate、最低验证累积规则和 fallback，不再要求路径副本留在文档里”
- `tests/contract/test_engineering_guardrails_rollout_contract.py`
  - 从“docs 必须保留 contract 文件名 / step 文本副本”改成“docs 必须说明 changed-file classification vocabulary、registry ownership、累积验证和 fallback 规则”
- `.pre-commit-config.yaml`
  - 只验证 hook 仍指向 `python -m tools.guardrail_targets pre-commit-check-modularity`

- [ ] **Step 4: 跑最终 guardrail 验证**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_guardrail_targets.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py
```

Expected:
- PASS

额外回归：

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q tests/unit/tools/test_run_guardrails_modes.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 docs / contract consumer 收口**

```bash
git add \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py
git commit -m "docs(governance): 收紧 guardrail 真相源职责边界"
```
