# Netdisk Rapid

`services/netdisk_rapid` provides the backend runtime contracts for rapid-transfer style delivery from netdisk sources into 115 targets.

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

The package owns these contracts:

- 115 分享链接不属于 Rapid 来源，继续由 Telegram 原有分享链路处理。
- 阿里分享：经 OpenList `AliyundriveShare` 驱动读源，再按哈希秒传到 115。
- SubNotifyHub 创建的夸克/UC 临时来源：确认后由 OpenList 移动到 115。
- 用户持久路径和只读分享挂载：不自动移动。

- provider detection for supported share URLs;
- a provider-native probe extension point (currently no probe is registered; sources are read through OpenList);
- OpenList API path/share/list/link operations and strict range readers;
- strict rapid and explicit hybrid-hash material resolution;
- 115 normal/open rapid request shaping, sign_check proof, auth/rate-limit/error mapping;
- optional `rapid_then_upload` fallback only when global and request policy both allow it and the rapid failure is `TARGET_RAPID_MISS`;
- batch directory pagination, non-recursive directory skip records, recursive expansion, child dedupe, cancel/retry/resume aggregation;
- task, attempt, material, proof, link, batch, and temporary resource audit records.

## OpenList dynamic storage

- Dynamic OpenList fallback only accepts the fixed provider registry. OpenList capability discovery is the availability source; HTTP 404/405 on the capability endpoint enters legacy create-probe mode, while auth/network/5xx errors remain failures.
- Resource ids are deterministic and do not embed raw share ids: `openlist-dynamic:<provider>:<share_id_hash>`.
- Concurrent acquire of the same resource is create-once within the process; owner leases prevent cleanup while any active lease remains.
- Cleanup deletes only resources recorded by this runtime store and only when expired with no active owner. OpenList 404/not-found delete is treated as cleanup done; other failures increment `cleanup_attempt_count` and store a redacted `last_error`.

## Sensitive data boundary

- `CLOUD115_COOKIE` is only sent in 115 normal HTTP headers.
- `NETDISK_RAPID_OPENLIST_TOKEN`, OpenList download links, Cookies, Bearer tokens, 115 open access tokens, and refresh tokens must not be written in plaintext to task records, attempts, API responses, or error messages.
- 115 open strategies accept a `token_provider` method boundary; observed access/refresh token values are tracked only for in-process redaction.

## Verification boundary

P0+P1 is verified with unit, contract, and fake-server integration tests. Real shared/production credential changes still require a manual sandbox smoke with real OpenList and 115 credentials; CI may keep credentials empty because missing transports fail per task with stable error codes instead of blocking startup.

## Non-goals

- No P2 UI task center in this package.
- No CloudDrive2 adapter in P0+P1.
- No source-cookie hosting for any share provider; share access is delegated to the configured OpenList source layer.
- No claim that OpenList/CD2 is “universal rapid transfer”; they are source reading layers.
