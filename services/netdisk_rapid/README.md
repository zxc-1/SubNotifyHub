# Netdisk Rapid

`services/netdisk_rapid` provides the backend runtime contracts for ingesting OpenList-readable netdisk sources into 115.

## Default runtime boundary

- `NETDISK_RAPID_ENABLED=true` by default. Operators can explicitly set it to `false`; disabled submit calls return `NETDISK_RAPID_DISABLED`, and history/query endpoints can still read existing runtime records.
- Runtime settings remain under `settings/cloud115.py` as the single authority source for `NETDISK_RAPID_*`.
- Runtime task/cache/temp-resource state uses the isolated SQLite store resolved from `/data/netdisk_rapid/runtime.db`; this does **not** modify the production application database schema.
- The app lifecycle wires a singleton runtime facade/store/worker when enabled and shuts it down through `bootstrap/lifecycle_hooks.py`.

## Admin API semantics

The P0+P1 HTTP surface is backend-only:

- `POST /api/netdisk-rapid/tasks` returns a task receipt (`task_id`, `kind="task"`, `status="pending"`) for single-file sources.
- OpenList directory submissions return a batch receipt (`batch_id`, `kind="batch"`, `expansion_status="pending"`) and do not wait for pagination/expansion.
- `GET /api/netdisk-rapid/tasks` returns `{items, next_cursor}`; never a bare list.
- `GET /api/netdisk-rapid/capabilities` returns the redacted OpenList capability status in fixed provider order; `refresh=true` explicitly bypasses the 60-second cache.
- `GET /api/netdisk-rapid/tasks/{task_id}` and `/batches/{batch_id}` return execution views with progress/status/error fields.
- retry/cancel operations reuse the existing `task_id` / `batch_id` and append attempt records instead of creating replacement records.

## Source and transfer boundary

The package owns one production flow:

1. Resolve each supported share or explicit OpenList path to a readable OpenList file.
2. Attempt 115 hash rapid transfer only when OpenList already exposes a usable SHA1; bounded range reads are limited to preid/sign-check material.
3. If rapid transfer is unavailable or unsuccessful, transfer through OpenList: managed provider-saved sources use `move`, while readonly temporary mounts and persistent user paths use `copy`.
4. Verify the destination file under the OpenList 115 mount, then release and delete only SubNotifyHub-managed temporary resources.

The production worker does not compute a full-file SHA1, use the 115 SDK upload fallback, or require a second confirmation after rapid transfer misses. Historical `rapid_then_upload`, `hybrid_hash_then_rapid`, and move-only records remain decodable for task history.

- 115 分享链接不属于 Rapid 来源，继续由 Telegram 原有分享链路处理。
- 当前分享入口包括夸克/UC 保存桥，以及 OpenList 可读取的 123/PikPak/阿里分享驱动；显式 OpenList 持久路径也可直接提交。
- 批量目录展开、子项去重、取消、重试、重启恢复和审计记录沿用现有任务合同。

## OpenList dynamic storage

- Dynamic OpenList source resolution only accepts the fixed provider registry. OpenList capability discovery is the availability source; HTTP 404/405 on the capability endpoint enters legacy create-probe mode, while auth/network/5xx errors remain failures.
- Resource ids are deterministic and do not embed raw share ids: `openlist-dynamic:<provider>:<share_id_hash>`.
- Concurrent acquire of the same resource is create-once within the process; owner leases prevent cleanup while any active lease remains.
- Cleanup deletes only resources recorded by this runtime store and only when expired with no active owner. OpenList 404/not-found delete is treated as cleanup done; other failures increment `cleanup_attempt_count` and store a redacted `last_error`.

## Sensitive data boundary

- `CLOUD115_COOKIE` is only sent in 115 normal HTTP headers.
- `NETDISK_RAPID_OPENLIST_TOKEN`, OpenList download links, Cookies, Bearer tokens, 115 open access tokens, and refresh tokens must not be written in plaintext to task records, attempts, API responses, or error messages.
- 115 open strategies accept a `token_provider` method boundary; observed access/refresh token values are tracked only for in-process redaction.

## PowerList contract smoke

The contract smoke reads its token only from `NETDISK_RAPID_OPENLIST_TOKEN`. Create a safe baseline with the read-only `snapshot` command:

```bash
test -n "$NETDISK_RAPID_OPENLIST_TOKEN" && NETDISK_RAPID_OPENLIST_BASE_URL="${NETDISK_RAPID_OPENLIST_BASE_URL:-http://127.0.0.1:5244}" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py snapshot --output "${POWERLIST_SMOKE_BASELINE:-/tmp/powerlist-contract-baseline.json}"
```

Verify the required drivers, baseline storage tuples, and the unique working `115 Open` storage without issuing filesystem writes:

```bash
test -n "$NETDISK_RAPID_OPENLIST_TOKEN" && NETDISK_RAPID_OPENLIST_BASE_URL="${NETDISK_RAPID_OPENLIST_BASE_URL:-http://127.0.0.1:5244}" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py verify --baseline "${POWERLIST_SMOKE_BASELINE:-/tmp/powerlist-contract-baseline.json}"
```

Only the explicit `transfer` command issues a PowerList copy. Run it with isolated fixture paths supplied through environment variables:

```bash
test -n "$NETDISK_RAPID_OPENLIST_TOKEN" && test -n "$POWERLIST_SMOKE_SOURCE" && test -n "$POWERLIST_SMOKE_DESTINATION" && NETDISK_RAPID_OPENLIST_BASE_URL="${NETDISK_RAPID_OPENLIST_BASE_URL:-http://127.0.0.1:5244}" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py transfer --source "$POWERLIST_SMOKE_SOURCE" --destination "$POWERLIST_SMOKE_DESTINATION"
```

Add `--exercise-cancel-retry` only for a large file in an isolated fixture. It cancels and retries the same copy task, and deliberately fails if the copy completes before cancellation. Snapshot files contain only whitelisted storage tuples, driver names, and provider readiness; do not replace the environment-variable placeholders with credentials, share URLs, or storage addition data in documentation.

## Verification boundary

P0+P1 is verified with unit, contract, and fake-server integration tests. Real shared/production credential changes still require a manual sandbox smoke with real OpenList and 115 credentials; CI may keep credentials empty because missing transports fail per task with stable error codes instead of blocking startup.

## Non-goals

- No P2 UI task center in this package.
- No CloudDrive2 adapter in P0+P1.
- No source-cookie hosting for any share provider; share access is delegated to the configured OpenList source layer.
- “Any netdisk” means any source that the configured OpenList instance can read through a supported share driver, a SubNotifyHub save bridge, or an explicit persistent path.
