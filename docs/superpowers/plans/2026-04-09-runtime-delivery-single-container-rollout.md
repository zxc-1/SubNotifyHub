# Runtime Delivery Single-Container Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 runtime delivery spec 落成真正可执行的单容器正式交付合同：`single-container + APP_ROLE=all`、`/livez /readyz /startupz /health`、最小观测出口、runtime baseline 与 nightly 留证全部围绕一个运行单元收口。

**Architecture:** 这份计划严格只服务单容器正式姿势，不再为 split / 多容器预留实现任务。做法是先用 contract 和 unit 测试锁住单容器 truth source 与 probe 状态机，再抽一层共享 runtime delivery contract 供 `/health` 体系和 baseline 脚本共用，最后把 Docker / compose / nightly / docs 全部切到同一套单容器证据面。

**Tech Stack:** FastAPI, Python 3.12, pytest, Docker Compose, GitHub Actions, Prometheus text metrics, Markdown docs

---

## Scope Check

这份 plan 只覆盖以下运行交付实现面：

- 单容器 `APP_ROLE=all` 的正式交付合同
- `/livez`、`/readyz`、`/startupz`、`/health` 的对外语义
- `reason codes` 与最小观测出口
- 单容器 runtime baseline 与 nightly/manual 留证
- Docker / compose / docs 的单容器 truth source 同步

明确不包含：

- 恢复 split / 多容器 / `api-only` / `worker-only` 为正式交付姿势
- PR Gate / pre-commit / tests-only 分类等工程门禁工作
- 业务 owner 重构、crawler/share/parser 热点拆分
- 外部 deploy 仓、Kubernetes、Helm 模板

## File Map

- Create: `tests/contract/test_runtime_delivery_single_container_contract.py`
  - 锁定单容器正式交付姿势、历史 split 样例降级、nightly/runtime baseline 产物命名与 docs sync。
- Create: `tests/unit/test_runtime_probe_contract.py`
  - 锁定 `/livez /readyz /startupz /health /metrics` 的 payload、HTTP status、兼容字段与 reason codes。
- Create: `core/runtime_delivery_contract.py`
  - 单容器 runtime delivery 的共享常量、reason codes、probe payload builder、状态映射 helper。
- Modify: `api/health.py`
  - 正式 probe 入口和 `/health` 兼容映射；已有 `/metrics` exporter 继续复用，不在这里重造第二套路由。
- Verify only: `api/router.py`
  - `/metrics` 路由归属固定留在现有 router 组装链路；本轮不允许额外挂出第二个 `/metrics` 入口。
- Create: `scripts/runtime_baseline.py`
  - 真正的单容器 runtime baseline：真实启动、真实 HTTP probe、真实 `/metrics`、真实重启恢复样本。
- Modify: `scripts/day1_baseline.py`
  - 给 Day 1 baseline 补充机器可读的 `baseline_kind` / `posture` 标记，避免再被误读成 runtime baseline。
- Create: `docs/runtime_baseline.md`
  - 单容器 runtime baseline 的执行命令、产物命名、通过标准。
- Modify: `docs/day1_baseline.md`
  - 明确 Day 1 是“功能基线”，并指向新的 runtime baseline 文档。
- Modify: `docker-compose.yaml`
  - 单容器正式姿势下的 healthcheck 与环境约束。
- Modify: `Dockerfile`
  - 镜像级 `HEALTHCHECK` 从兼容 `/health` 切向正式 probe。
- Modify: `.github/workflows/ci-nightly.yml`
  - 接入 runtime baseline 执行与 artifact 上传。
- Modify: `docs/docker-build.md`
  - 文档化单容器 probe、baseline、nightly/manual 留证。
- Verify only: `bootstrap/bootstrap_app_factory.py`
  - 现有 `APP_ROLE=all` 路径已经通过 `build_api_router()` 暴露 API surface；除非 unit 证明新 probe 没挂出，否则本轮不应改它。
- Verify only: `docker-entrypoint.sh`
  - 本轮不再改它的单容器语义，只验证与正式合同一致。
- Verify only: `core/metrics.py`
  - 复用已有 Prometheus text exporter，不重新发明 metrics collector。
- Verify only: `api/metrics.py`
  - 现有 `/metrics` 已经存在；本轮默认只验证它与新 probe / baseline 合同不打架。

## Task 1: 锁定单容器正式合同与 probe rollout 红灯

**Files:**
- Create: `tests/contract/test_runtime_delivery_single_container_contract.py`
- Create: `tests/unit/test_runtime_probe_contract.py`

- [ ] **Step 1: 写失败 contract，锁定单容器 truth source 与 runtime baseline 目标**

在 `tests/contract/test_runtime_delivery_single_container_contract.py` 先写最小红灯，至少覆盖：

```python
def test_docker_compose_default_is_single_container_all() -> None:
    compose = yaml.safe_load(Path("docker-compose.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["subnotifyhub"]
    assert service["environment"]["APP_ROLE"] == "all"
    assert service["build"]["target"] == "runtime-browser"

def test_split_compose_is_marked_as_historical_only() -> None:
    text = Path("docker-compose.split.yaml").read_text(encoding="utf-8")
    assert "历史样例" in text
    assert "不属于当前正式交付目标" in text

def test_runtime_baseline_assets_exist_and_use_single_container_naming() -> None:
    assert Path("scripts/runtime_baseline.py").exists()
    assert Path("docs/runtime_baseline.md").exists()
```

再在 `tests/unit/test_runtime_probe_contract.py` 写 unit 红灯，明确当前目标接口：

```python
def test_single_container_all_exposes_formal_probe_routes(monkeypatch) -> None:
    monkeypatch.setenv("APP_ROLE", "all")
    app = create_app()
    with TestClient(app) as client:
        for path in ["/livez", "/readyz", "/startupz", "/health", "/metrics"]:
            resp = client.get(path)
            assert resp.status_code in {200, 503}
```

目前这些测试应主要因为仓里还没有 `/livez /readyz /startupz` 而变红；`/health` 与现有 `/metrics` 应继续作为兼容/观测基线保留，不能被这轮实现顺手打坏。

- [ ] **Step 2: 运行测试，确认红灯准确**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_runtime_delivery_single_container_contract.py \
  tests/unit/test_runtime_probe_contract.py
```

Expected:
- FAIL
- 失败点明确指向缺少新 probe 或缺少 runtime baseline 资产

- [ ] **Step 3: 只补测试骨架，不提前动实现**

如果断言消息太含糊，就收紧提示语，例如：

```python
assert resp.status_code != 404, f"{path} 尚未落地正式 probe 合同"
```

不要在这一步顺手去改 `api/health.py`。

- [ ] **Step 4: 重跑红灯，确认失败仍稳定且可读**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_runtime_delivery_single_container_contract.py \
  tests/unit/test_runtime_probe_contract.py
```

Expected:
- FAIL
- 报错信息能直接告诉实现者少了哪一个 probe / baseline surface

- [ ] **Step 5: 提交测试红灯基线**

```bash
git add \
  tests/contract/test_runtime_delivery_single_container_contract.py \
  tests/unit/test_runtime_probe_contract.py
git commit -m "test(runtime): 锁定单容器运行交付合同"
```

## Task 2: 落地共享 runtime delivery contract 与正式 probes

**Files:**
- Create: `core/runtime_delivery_contract.py`
- Modify: `api/health.py`
- Verify only: `api/router.py`
- Verify only: `bootstrap/bootstrap_app_factory.py`
- Verify only: `api/metrics.py`
- Modify: `tests/unit/test_runtime_probe_contract.py`

- [ ] **Step 1: 写失败 unit 测试，锁定状态机与 payload 词表**

在 `tests/unit/test_runtime_probe_contract.py` 补细化断言，至少覆盖：

- `/livez` 只允许 `status in {"ok", "failed"}`
- `/readyz` 允许 `ok / degraded / not_ready / failed`
- `/startupz` 允许 `starting / ok / failed`
- `/startupz.phase` 只允许 `bootstrap / dependency_init / role_init / steady`
- `/health` 的 `degraded` 必须等于 `status == "degraded"`
- `/health` 的 HTTP status 必须与 `/readyz` 保持同级，不能更宽松
- 正式单容器合同下 `role` 必须是 `all`
- 非 `ok` 时必须返回 `reasons`
- `role=all` 的 readiness matrix 必须实例化成 repo 内关键项 / 可选项，而不是只写抽象词表：
  - API 面关键项：HTTP surface 已挂载、`app.state.startup_report.ready_at` 已写入、关键配置/预检未失败
  - Worker 面关键项：`app.state.notifier_worker` 已创建且进入运行态、`app.state.ctx` 已装配、最小任务消费待命状态可被探针读取
  - 可选降级项：metrics 增强、DashboardHealthService、Cloud115/Hotlist/HDHive/Crawler 等旁路能力只能映射为 `degraded`，不能冒充 `ok`
  - 任一面关键项失败时，整体只能是 `not_ready/failed`；只有两面都还保有最低职责时才允许 `degraded`

示例：

```python
def test_readyz_uses_single_container_all_payload_shape(monkeypatch) -> None:
    monkeypatch.setenv("APP_ROLE", "all")
    app = create_app()
    with TestClient(app) as client:
        ready = client.get("/readyz")
        health = client.get("/health")
        startup = client.get("/startupz")
        body = ready.json()["data"]
        startup_body = startup.json()["data"]
    assert body["role"] == "all"
    assert body["status"] in {"ok", "degraded", "not_ready", "failed"}
    assert health.status_code == ready.status_code
    assert startup_body["phase"] in {"bootstrap", "dependency_init", "role_init", "steady"}
    if body["status"] != "ok":
        assert body["reasons"]
```

- [ ] **Step 2: 运行 unit 测试，确认当前状态机尚未存在**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/unit/test_runtime_probe_contract.py
```

Expected:
- FAIL
- 失败原因指向 `/livez` / `/readyz` / `/startupz` 尚未实现，或 `/health` payload 还没对齐正式合同

- [ ] **Step 3: 创建共享 contract helper，并让 `api/health.py` 只负责拼装**

在 `core/runtime_delivery_contract.py` 放入：

- `REASON_CODES` 常量
- `build_livez_payload(...)`
- `build_readyz_payload(...)`
- `build_startupz_payload(...)`
- `map_health_payload_from_readyz(...)`
- `normalize_reason_codes(...)`
- `evaluate_api_readiness(...)`
- `evaluate_worker_readiness(...)`
- `combine_all_role_readiness(...)`

最小骨架示例：

```python
ROLE_ALL = "all"

REASON_CODES = {
    "startup_incomplete",
    "bootstrap_failed",
    "dependency_unavailable",
    "api_surface_unavailable",
    "worker_loop_unavailable",
    "optional_capability_degraded",
    "fail_open_active",
    "suppressed_exception",
    "metrics_unavailable",
}
```

然后在 `api/health.py`：

- 新增 `/livez`
- 新增 `/readyz`
- 新增 `/startupz`
- 让 `/health` 复用共享 helper，而不是继续单独手搓 payload
- 把 `startupz.phase`、`/health` 与 `/readyz` 的 HTTP status 对齐写成硬逻辑，而不是留给调用方脑补
- 保留现有 `/metrics` 路由归属：继续由 `api/metrics.py` 暴露、由 `api/router.py` 挂载；本轮不迁移、不复制第二个 `/metrics`
- 若 contract 暴露出指标合同缺口，只允许补 `core/metrics.py` 的 exporter 内容，或在 `api/metrics.py` 上做最小增量，不允许把 `/metrics` 塞回 `api/health.py`

`bootstrap/bootstrap_app_factory.py` 默认只验证、不改动：

- 先确认现有 `APP_ROLE=all` 路径已经通过 `build_api_router()` 自动暴露新 probes
- `worker` 分支继续保留兼容 `/health`
- 不为 `worker-only` 创建新的正式 probe 合同
- 只有当 unit 证明 `create_app()` 在 `APP_ROLE=all` 下没有挂出新 probe 时，才追加最小接线改动

`role=all` 的 repo 内 readiness matrix 最低实例化要求：

| 维度 | 关键项（失败即 `not_ready/failed`） | 可选降级项（只能映射 `degraded`） |
| --- | --- | --- |
| API 面 | `startup_report.ready_at` 已写入；关键预检/配置未失败；最小 HTTP surface 可响应 | `/metrics` 增强字段、Dashboard 健康增强、非关键外部 enrich |
| Worker 面 | `notifier_worker` 已创建且 `running_workers > 0`；`ctx` 已绑定；最小任务消费待命状态已建立 | Hotlist / Cloud115 / HDHive / Crawler / 可选旁路能力 |
| `all` 聚合 | API 与 Worker 两面关键项都满足；`/health` 与 `/readyz` HTTP status 保持同级 | 任一面仅出现可选降级，且另一面仍满足最低职责 |

- [ ] **Step 4: 重跑 unit 测试，确认 probes 与 `/metrics` 已经可用**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/unit/test_runtime_probe_contract.py \
  tests/unit/test_worker_health_route_pr5.py
```

Expected:
- PASS
- `APP_ROLE=all` 下 `/livez /readyz /startupz /health` 与现有 `/metrics` 均可访问
- `APP_ROLE=worker` 的兼容 `/health` 旧测试仍然通过

- [ ] **Step 5: 提交 probe 合同实现**

```bash
git add \
  core/runtime_delivery_contract.py \
  api/health.py \
  api/metrics.py \
  bootstrap/bootstrap_app_factory.py \
  tests/unit/test_runtime_probe_contract.py
git commit -m "feat(runtime): 落地单容器健康探针合同"
```

## Task 3: 建立 runtime baseline 脚本与功能基线边界

**Files:**
- Modify: `tests/contract/test_runtime_delivery_single_container_contract.py`
- Create: `scripts/runtime_baseline.py`
- Create: `docs/runtime_baseline.md`
- Modify: `scripts/day1_baseline.py`
- Modify: `docs/day1_baseline.md`

- [ ] **Step 1: 写失败 contract，锁定 runtime baseline 产物命名和 Day 1 边界**

在 contract 文件追加断言：

- `scripts/runtime_baseline.py` 必须输出 `runtime-single-container-all-<timestamp>.json`
- `docs/runtime_baseline.md` 必须明确 `single-container + all`
- `docs/day1_baseline.md` 必须明确自己是“功能基线”，不是 runtime baseline

示例：

```python
def test_runtime_baseline_doc_and_script_use_single_container_artifact_naming() -> None:
    doc = Path("docs/runtime_baseline.md").read_text(encoding="utf-8")
    script = Path("scripts/runtime_baseline.py").read_text(encoding="utf-8")
    assert "runtime-single-container-all-" in doc
    assert "runtime-single-container-all-" in script
    assert "功能基线" in Path("docs/day1_baseline.md").read_text(encoding="utf-8")
```

- [ ] **Step 2: 运行 contract，确认 runtime baseline 资产尚未存在**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_runtime_delivery_single_container_contract.py::test_runtime_baseline_doc_and_script_use_single_container_artifact_naming
```

Expected:
- FAIL

- [ ] **Step 3: 实现 `scripts/runtime_baseline.py` 与两份文档同步**

`scripts/runtime_baseline.py` 最低职责：

- 先执行 `docker compose config`，把配置可解析性与关键摘要写进 runtime baseline 产物
- 用 `subprocess` 调 `docker compose up -d --build`
- 默认走 repo-local 最小环境，并显式打开 fake / dry-run 语义来替代 Telegram、外部 API、浏览器抓取等仓外依赖
- 轮询 `/startupz`、`/readyz`、`/livez`、`/health`
- 拉取 `/metrics`
- 记录 `status / degraded / reasons / role`
- 执行一次 `docker compose restart subnotifyhub`
- 再次轮询 probes，确认恢复
- 在 `finally` 里执行 `docker compose down -v`，避免把脏容器和脏卷留在本地
- 若 `docker compose` 不可用或启动失败，必须非零退出并带清楚的失败阶段，不得把“没跑起来”写成 baseline 通过
- 输出到 `data/baseline/runtime-single-container-all-<timestamp>.json`

报告骨架示例：

```python
report = {
    "generated_at_utc": ...,
    "executed_commands": [...],
    "posture": "single-container",
    "role": "all",
    "compose_config": {"ok": True, "summary": "..."},
    "probe_results": {...},
    "metrics_reachable": True,
    "restart_recovery": {...},
    "summary": {...},
    "coverage": {...},
}
```

同步文档：

- `docs/runtime_baseline.md`：写执行命令、通过标准、artifact 命名
- `docs/day1_baseline.md`：改成“功能基线”并链接新文档
- `scripts/day1_baseline.py`：补 `baseline_kind="day1_functional"`、`posture="single-container"` 之类的机器可读字段
- baseline 产物至少记录：`docker compose config` 结果、执行命令、时间戳、姿势、角色、关键 `status/reasons`、结果摘要、覆盖范围；不要只留一坨人肉笔记

- [ ] **Step 4: 本地跑 runtime baseline 脚本，确认能产出 artifact**

Run:

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py
```

Expected:
- Exit code 0
- 生成 `data/baseline/runtime-single-container-all-<timestamp>.json`
- 报告里至少包含 `compose_config`、probes、metrics、restart recovery、`executed_commands`、`summary`

- [ ] **Step 5: 提交 baseline 资产**

```bash
git add \
  scripts/runtime_baseline.py \
  docs/runtime_baseline.md \
  scripts/day1_baseline.py \
  docs/day1_baseline.md \
  tests/contract/test_runtime_delivery_single_container_contract.py
git commit -m "feat(runtime): 增加单容器运行基线脚本"
```

## Task 4: 切正式 probe、同步 Docker / nightly / docs truth source

**Files:**
- Modify: `docker-compose.yaml`
- Modify: `Dockerfile`
- Modify: `.github/workflows/ci-nightly.yml`
- Modify: `docs/docker-build.md`
- Modify: `tests/contract/test_runtime_delivery_single_container_contract.py`

- [ ] **Step 1: 写失败 contract，锁定 healthcheck 与 nightly 留证已经切到正式 probe**

在 contract 文件追加断言：

- `docker-compose.yaml` healthcheck 不再只打 `/health`
- `Dockerfile` `HEALTHCHECK` 不再只打 `/health`
- `ci-nightly.yml` 调用 `scripts/runtime_baseline.py`
- nightly 上传 `runtime-baseline-single-container-all` 相关 artifact

示例：

```python
def test_runtime_truth_sources_use_formal_single_container_probe_and_baseline() -> None:
    compose = Path("docker-compose.yaml").read_text(encoding="utf-8")
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    nightly = Path(".github/workflows/ci-nightly.yml").read_text(encoding="utf-8")
    assert "/readyz" in compose
    assert "/readyz" in dockerfile
    assert "scripts/runtime_baseline.py" in nightly
    assert "runtime-baseline-single-container-all" in nightly
```

- [ ] **Step 2: 运行 contract，确认当前 truth source 还没切换**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_runtime_delivery_single_container_contract.py::test_runtime_truth_sources_use_formal_single_container_probe_and_baseline
```

Expected:
- FAIL

- [ ] **Step 3: 修改 `docker-compose.yaml`、`Dockerfile`、`ci-nightly.yml`、`docs/docker-build.md`**

最小实现要求：

- `docker-compose.yaml` healthcheck 切到 `/readyz`
- `Dockerfile` `HEALTHCHECK` 切到 `/readyz`
- `ci-nightly.yml` 在 regression job 末尾执行 `scripts/runtime_baseline.py`
- nightly 上传前校验 baseline JSON 内存在 `compose_config`、`executed_commands`、`summary`
- nightly 把最新 `data/baseline/runtime-single-container-all-*.json` 复制为 `artifacts/runtime-baseline-single-container-all.json` 后再上传
- `docs/docker-build.md` 新增正式 probe 列表、runtime baseline 命令和 artifact 说明

如果你担心启动期误判，可在 compose / Dockerfile 里适当调 `start_period`，但不要绕开 `/readyz` 正式合同。

- [ ] **Step 4: 运行 contract + 脚本烟测，确认 truth source 已切正式 probe**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_runtime_delivery_single_container_contract.py
```

Expected:
- PASS

Run:

```bash
docker compose config
```

Expected:
- Exit code 0

Run:

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py
```

Expected:
- Exit code 0
- 新 artifact 仍能生成

- [ ] **Step 5: 提交 truth source 同步与 nightly 留证**

```bash
git add \
  docker-compose.yaml \
  Dockerfile \
  .github/workflows/ci-nightly.yml \
  docs/docker-build.md \
  tests/contract/test_runtime_delivery_single_container_contract.py
git commit -m "ci(runtime): 接入单容器运行交付留证"
```

## Final Verification

- [ ] **Step 1: 跑 runtime contract + unit**

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_runtime_delivery_single_container_contract.py \
  tests/unit/test_runtime_probe_contract.py \
  tests/unit/test_worker_health_route_pr5.py
```

Expected:
- PASS

- [ ] **Step 2: 跑单容器 runtime baseline**

```bash
PYTHONPATH=. .venv/bin/python scripts/runtime_baseline.py
```

Expected:
- Exit code 0
- 生成最新 `data/baseline/runtime-single-container-all-<timestamp>.json`

- [ ] **Step 3: 跑功能基线，确认 Day 1 没被 runtime baseline 搞坏**

```bash
PYTHONPATH=. .venv/bin/python scripts/day1_baseline.py
```

Expected:
- Exit code 0
- 生成 `data/baseline/day1-baseline-<timestamp>.json`

- [ ] **Step 4: 做一次最小 Docker truth source 烟测**

```bash
docker compose config
docker compose up -d --build
curl -fsS http://localhost:8001/livez
curl -fsS http://localhost:8001/readyz
curl -fsS http://localhost:8001/startupz
curl -fsS http://localhost:8001/health
curl -fsS http://localhost:8001/metrics | head
docker compose down -v
```

Expected:
- 五个 endpoint 都可达
- `/metrics` 返回 Prometheus 文本

- [ ] **Step 5: 汇总提交**

```bash
git log --oneline -n 4
```

Expected:
- 能看到本计划对应的 4 个 Conventional Commit
