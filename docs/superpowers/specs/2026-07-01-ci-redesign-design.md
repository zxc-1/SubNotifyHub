# SubNotifyHub CI 重设计方案（数据驱动极简版）

日期：2026-07-01
仓库：`SubNotifyHub`
分级：C（CI 门禁，跨 workflow 改动）
状态：设计已定稿，待按轮次实施。

## 1. 结论

CI 偏重的根因是 **同一批测试跑了两遍 + 该并行的串行**，不是「测试选得不够聪明」。
因此方案只围绕两件事：**消除重复、并行化**。明确 **不引入** selected/contract 路由系统——
Phase 0 实测证明全量跑在「去重 + 并行」后即可压到 ~100s 量级，不值得为裁剪测试集而承担漏跑风险。

```text
先测基线 → 删 strict 双跑 → unit/integration 并行 → 前端快慢拆 job → （数据不支持路由，搁置）
```

## 2. Phase 0 实测基线

本地实测（`.venv/bin/python3.12`，895 文件 / 4095 用例，单跑互不并行）：

| Stage | 普通 env (`real / user`) | strict env (`real / user`) | 观察 |
|---|---:|---:|---|
| unit | 320s / 81s | 310s / 74s | 两 env 几乎相同；**240s 在干等，CPU 仅 81s** |
| integration | 53s / 10s | 53s / 10s | 同为等待型 |

strict env 实际只比普通多两个环境变量 `SAFE_CONTEXT_STRICT=1` / `CI_LOG_STRICT=1`，
unit-strict 另加 `-W error::pytest.PytestUnhandledThreadExceptionWarning`——
即 strict 是普通跑的 **真超集**，跑相同的 target。

两条数据钉死方案：

1. **双跑 = 把全套真的跑两遍**（strict 不比普通慢）。删普通那遍稳省约 50%。
2. **unit 是等待型而非 CPU 型**（`user ≪ real`）。8 核并行几乎免费提速，理论可把 320s 压到 ~100s。

> 基线测量副产物：`refactor/shared-modal-unification` 分支当前本地 pr-gate 为红——
> `tests/unit/test_dedup_api_package_live_exports_pr67.py` 有一个真实 fail（重构遗留）。
> CI 改动需在绿色基线（main）上验证，故 CI 工作不在该重构分支进行。

## 3. 当前 CI 入口

- `.github/workflows/ci.yml`：PR 后端 gate（含 unit 普通+strict、integration 普通+strict 双跑）。
- `.github/workflows/ci-full.yml`：main smart suite（同样 `cmd` + `cmd_strict` 双跑）。
- `.github/workflows/ci-nightly.yml`：nightly 全量（定位正确，不动）。
- `.github/workflows/frontend.yml`：前端单 job 九步串行。
- `tools/guardrail_targets.py`：本地与 CI 共用 runner；`_run_unit_stage` 写死跑整个 `tests/unit`。

## 4. 四刀（按收益排序）

### 刀 1：strict 唯一化（删普通那一遍）— 第一轮

- `tools/guardrail_targets.py`：`pr-gate-unit-fast` / `pr-gate-targeted-integration` 的默认
  `all` 语义改为「只跑 strict」。普通 stage 保留但仅供手动诊断，不进默认路径。
- `ci.yml` + `ci-full.yml`：删除普通 step，**main 与 PR 一并删**（同一根因不分两次修）。
- 收益：后端 PR 测试墙钟约 750s → 375s。
- 设计取舍：在 **runner 层** 统一语义，而非「workflow 显式调 strict、本地保留双跑」。
  后者会导致本地 `npm run pr:gate:*` 与 CI 行为分叉，违反 CLAUDE.md「本地命令与 CI runner
  通过 `guardrail_targets` 保持一致」的约束。

### 刀 2：unit/integration 并行（`pytest-xdist -n auto`）— 第二轮

- unit 为等待型套件，并行收益可能高于刀 1。
- **前置：需新增 dev 依赖 `pytest-xdist`**（`requirements/requirements-dev.txt`）。属新增依赖，
  实施前单独确认。
- 风险：并行要求测试间无共享状态（端口、临时文件、全局单例、固定 DB 路径）。
  做法：先小范围 `-n auto` 试跑定位冲突，冲突测试用 `@pytest.mark.serial`（或 `-n0` 分组）隔离，
  不得为通过而弱化断言。
- 单独成轮，因其引入依赖且需并行安全验证，不与刀 1 混。

### 刀 3：前端拆并行 job — 第三轮

`frontend.yml` 由单 job 九步串行拆为两个并行 job：

```text
fe-static: install → generate-types(stale 校验) → lint → typecheck → unit → build
fe-e2e:    install → build → playwright install chromium(加 cache) → e2e
```

- 总时间由较慢 job 决定，而非相加。
- 设计取舍：e2e **保留在 PR**（仅拆出并行），不下沉 nightly。UI 项目 e2e 回归代价高，
  只要并行不挡路就应作为 PR 门禁。
- 不改 `on.pull_request.paths`；不把条件跳过的 job 设为唯一 required check（避免 Pending 卡合并）。

### 刀 4：contract tier / 治理扫描路径化 — 不做

数据不支持。去重 + 并行后全量已够快，维护「路径→target」映射的漏跑风险大于收益。
若未来真实 CI 耗时复测显示仍慢，再单独立项评估。

## 5. 实施顺序与验证

每刀独立 PR，可单独回滚。

1. **第一轮（刀 1）**：先写/改 RED contract 测试，证明 PR/main workflow 不再含普通 step、
   只含 strict；再改 runner 与 workflow。
   验证：`pytest -q tests/contract/test_pr_gate_runner_delegation_contract.py`（动手前先确认该断言现状）
   + 本地 `pr-gate-unit-fast`、`pr-gate-targeted-integration` strict 单跑通过。
2. **第二轮（刀 2）**：确认新增 `pytest-xdist` → `-n auto` 小范围验证并行安全 → 全量。
3. **第三轮（刀 3）**：前端拆 job + playwright 浏览器缓存。
4. 之后用真实 CI 耗时复测；仅当数据显示仍慢才重新评估刀 4。

## 6. 回滚

- 刀 1：恢复普通 unit/integration step 与 `all` 双跑语义。
- 刀 2：去掉 `-n auto` 与 `pytest-xdist` 依赖。
- 刀 3：前端合回单 job。

## 7. 前置障碍

`refactor/shared-modal-unification` 分支本地 pr-gate 为红（见 §2 副产物）。
CI 改动须基于绿色 main 验证，因此：
- CI 工作从 main 切独立分支进行，不混入重构分支。
- 重构分支的遗留 fail 由其自身收尾，与本方案解耦。

## 8. 与 codex v1/v2 方案的差异

| 维度 | codex v2 | 本方案 |
|---|---|---|
| strict 去重实现 | workflow 显式调 strict，本地 `all` 不动 | runner 层统一，本地与 CI 一致 |
| main 双跑 | 未处理 | 与 PR 同刀一并删 |
| 并行（xdist） | 未提及 | 列为刀 2，收益可能最高（基线独有发现） |
| 前端 e2e | 倾向下沉 nightly | 保留 PR，仅拆并行 job |
| contract/治理路由 | 「按数据可能做」 | 数据不支持，明确搁置 |

根本分歧：codex 把 CI 当「需要更智能路由的系统」（多 phase、重写 manifest）；
本方案把它当「被重复与串行拖慢的系统」（去重 + 并行，不碰路由）。Phase 0 基线支持后者。
