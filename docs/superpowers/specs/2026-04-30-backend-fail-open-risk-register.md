# Backend Fail-Open Risk Register

本台账记录后端 fail-open、best-effort、accepted 与 broad-exception 风险分级。它不是替代测试，而是把风险 owner、验证命令和退出条件固定下来，避免同类问题一处处反复修。

## Categories

- `critical_fail_closed_required`: 删除、写入、鉴权、订阅状态、外部任务提交等关键路径，失败必须对调用方可见。
- `degrade_with_log_allowed`: 可降级继续，但必须结构化记录原因，且不能改变关键事实。
- `best_effort_allowed`: 审计、指标、UI 回刷、缓存刷新等非关键步骤，允许失败不阻塞主流程。
- `legacy_compat_temporary`: 兼容胶水，必须有 owner、到期条件和迁移验证。
- `critical_observability_gap`: 异常不可静默吞掉，必须有 owner warning 或明确失败契约。

## Required Risks

### admin-crawler-auth-boundary

- Category: `critical_fail_closed_required`
- Owner: `admin/routes_crawler.py`
- Status: fixed
- Risk: Admin crawler 订阅扫描接口曾缺少管理员鉴权，未登录请求可能触发扫描/读取后台状态。
- Mitigation: 非白名单 admin route 必须受 `get_admin_user` 保护。
- Verification: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_admin_auth_surface_contract.py tests/contract/test_crawler_admin_auth_boundary.py tests/unit/test_crawler_admin_chains_pr123.py`
- Expiry: permanent guardrail

### dedup-cleaner-no-client-fail-closed

- Category: `critical_fail_closed_required`
- Owner: `services/dedup/services/cleaner.py`
- Status: fixed
- Risk: 缺少 115 操作客户端时，真执行清理曾模拟成功，调用方会误以为文件已移动/删除。
- Mitigation: 非 dry-run 缺真实操作客户端时 fail-closed，API 全失败返回错误 envelope。
- Verification: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_cleaner.py tests/unit/test_dedup_clean_api.py`
- Expiry: permanent guardrail

### dedup-file-ops-no-client-fail-closed

- Category: `critical_fail_closed_required`
- Owner: `services/dedup/services/file_ops.py`
- Status: fixed
- Risk: 单文件清理缺少操作客户端或缺 `target_dir` 时曾可能降级为成功，破坏删除/移动事实。
- Mitigation: `trash/delete/move` 真执行失败必须返回失败结果，不允许模拟清理成功。
- Verification: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/property/test_file_ops.py`
- Expiry: permanent guardrail

### forward-bridge-subscription-accepted-scheduling

- Category: `critical_fail_closed_required`
- Owner: `forward_bridge/routes_subscription.py`
- Status: fixed
- Risk: 订阅/取消订阅后台任务调度失败时仍返回 `accepted`，Forward 端会误判任务已受理。
- Mitigation: `create_task_logged` 调度失败时清理 pending、关闭 coroutine，并返回 500 + runtime policy。
- Verification: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_forward_bridge_subscription_flow.py tests/unit/test_forward_bridge_subscription_workflow.py`
- Expiry: permanent guardrail

### web-access-open-many-limit-contract

- Category: `degrade_with_log_allowed`
- Owner: `web_access/service.py`
- Status: fixed
- Risk: `max_per_host` 曾只出现在返回值里，未真正限制同 host 并发，容易造成外部访问峰值失控。
- Mitigation: `open_many()` 为每个 host 建立 semaphore，并在单 URL 失败时返回 per-item error snapshot。
- Verification: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_service.py`
- Expiry: permanent guardrail

### tg-dispatch-message-swallowed-exception

- Category: `critical_observability_gap`
- Owner: `tg_bot/app/dispatch_message.py`
- Status: fixed
- Risk: TG message dispatch 入口曾存在 `except Exception: pass`，解析/兼容转换失败不可观测。
- Mitigation: 异常通过 `_warn_dispatch_message` 记录结构化 degraded context，并由 swallowed exception scanner 守门。
- Verification: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dispatch_message_exception_policy_r4_contract.py tests/unit/test_app_dispatch_message_direct_pending_rule_storage_pr134.py && PYTHONPATH=. .venv/bin/python3.12 -m tools.scan_swallowed_exceptions --brief`
- Expiry: permanent guardrail

## Legacy Temporary Risks

当前没有新的 `legacy_compat_temporary` 风险获准进入本轮；如后续新增，必须写 owner、到期条件和迁移验证命令。
