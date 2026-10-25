# Python Netdisk Rapid

`services/netdisk_rapid` implements nine share sources → 115 Cookie in Python. OpenList and PowerList are protocol references; the default runtime does not contact either service.

## Runtime

`NetdiskRapidRuntimeFactory` builds the native provider registry, task/batch workers, `NativeRapidExecutor`, `SpoolStore`, `Pan115UploadWriter`, and managed-resource cleanup. Telegram and the management UI share the same facade and persisted task records.

- Sources: Aliyun, Baidu, Quark, UC, 123, PikPak, Cloud189, Thunder, and Guangya. A 115 share continues through the project's existing 115 share feature.
- Target: `115_normal` using `CLOUD115_COOKIE`; Python SDKs `p115client` and `p115oss` own signing, encryption, and OSS requests.
- Runtime state remains in the existing isolated `/data/netdisk_rapid/runtime.db` JSON KV store, with the project's writable-path fallback. Spool content and `.rapid_credentials_key` live beside that database. No application database migration is required.
- Source credentials and share passwords use authenticated encryption. Source APIs expose field names and configuration status, never saved values. Back up the encryption key with runtime state; a missing key with existing ciphertext fails closed.
- Baidu optionally accepts official access/refresh tokens and account client credentials when the Cookie download API is restricted. Refresh uses the official Baidu OAuth endpoint; the account token is attached only to the official PCS download request and never forwarded to the CDN.
- UC can read original share links anonymously and preserves an existing account lease when configured. Saving a copy requires a Cookie. PikPak share reads can use device/captcha materials without OAuth; its GCID is not treated as a SHA1.

## Transfer and result semantics

1. Read the selected source's original-file metadata and SHA1. When necessary, save one copy into a recorded, isolated source directory and persist its task/file receipt before continuing.
2. With a known SHA1, try 115 rapid upload first. Read only the first 128 KiB for `preid` and any server-requested inclusive `sign_check` range. Without range access, try the SDK with available materials before deciding whether a full spool is required.
3. Without SHA1, stream the file once into a managed spool and calculate SHA1. On an explicit rapid miss, reuse this same spool for ordinary upload. Downloaded content must match any trusted source SHA1.
4. Persist the target receipt before metadata verification. Verify file ID, name, size, SHA1, and parent CID before recording success. Only actual hash reuse is `target_hash_rapid`; ordinary upload is `target_native_upload`.
5. Remove local spool content and recorded source copies after delivery. Preserve the original share file and the 115 delivery. Cleanup failures remain visible in attempts and managed-resource records.

Ordinary upload is the default miss fallback. A task can therefore generate a full source download and a full 115 upload. Use spool limits to bound local storage. Protocol/auth errors do not silently switch to upload or become success.

## Management API

All paths use the existing authenticated `/api/netdisk-rapid` router and response envelope.

| Endpoint | Behavior |
| --- | --- |
| `GET /capabilities` | Local native source state in fixed provider order; no remote capability probe |
| `GET /sources` | Public source IDs, field names, and configured status |
| `PUT /sources/{provider_id}` | Typed `{values: {...}}` patch; omitted fields stay saved, explicit empty fields clear values |
| `POST /shares/list` | `{raw_url, password?, cid?}` → `{entries, total}`; `cid` is the opaque directory ref |
| `POST /shares/selection` | `{raw_url, password?, refs, target_cid?, target_type?, directory?}` → file receipts or one directory batch receipt |
| `POST /tasks` | Native share URL, selected entry, or selected directory; one 115 Cookie target per submission |
| `GET /tasks`, `/tasks/{id}`, `/tasks/{id}/attempts`, `/batches/{id}` | Existing history, progress, and attempt views |
| Task/batch retry and cancel | Reuse the persisted ID and lifecycle; append attempts |
| `POST /media/resolve` | Existing display enrichment, independent of Rapid execution |

Selection requests require nonempty string refs and a numeric target CID. `directory=true` requires one directory ref and expands recursively. Malformed JSON or field types return the project's `422 VALIDATION_ERROR` envelope before runtime access. Credential key/decryption failures return a non-sensitive `503` error and preserve ciphertext.

## Recovery and cleanup

- Pending native tasks and batches resume at startup. Completed target receipts resume with verification only; a verified spool resumes without rereading or resaving its source.
- Worker shutdown preserves the recorded source copy for the interrupted task. User cancellation still uses managed cleanup. An incomplete spool must be read again; a complete spool and persisted OSS multipart session can resume directly.
- Telegram task, multi-selection, and directory receipt contexts are persisted before background dispatch. Automatic run changes carry an atomic origin record so pending receipts can follow recovery without inheriting a manual retry. Sending uses one Telegram request; absent or interrupted message receipts remain unknown and are not automatically replayed. Bot and chat authorization are checked again on recovery.
- Source save/mkdir/delete intents and multipart IDs are checkpointed. Lost write receipts remain explicit unknown outcomes; automatic retry does not repeat an unproven side effect.
- Cloud189 can reconcile a recorded delete only when a read of that exact file/folder ID confirms `FileNotFound`. Aliyun asynchronous folder recycle returns complete only after a read confirms that folder is gone or trashed.
- OSS multipart completion and empty-file single PUT persist `completion_requested` before the final write. `TARGET_UPLOAD_OUTCOME_UNKNOWN` retains the checkpoint for read-only verification; retry/cancel/delete must not discard that evidence or repeat completion.
- Failed-task deletion first cancels a known unfinished upload and cleans spool content. If cancellation cannot prove cleanup, the task/checkpoint remains.
- Managed source deletion uses account credentials and ownership records; an expired or missing share password does not block copy cleanup. Background cleanup checks owner state before clearing stale task-password ciphertext; active or unknown owners remain protected.
- Failed tasks retain the encrypted share password for retry after restart. Terminal cleanup clears it only while the task status, run, and secret reference still match; a concurrent retry preserves its password.

## Configuration and retired compatibility

`settings/cloud115.py` remains the settings authority. Active Rapid controls are enabled state, batch concurrency, temporary-resource TTL, cleanup interval/batch size, and spool maximum/minimum-free bytes. `NETDISK_RAPID_OPENLIST_BASE_URL`, `NETDISK_RAPID_OPENLIST_TOKEN`, Hybrid controls, and OpenList fallback settings are removed from the active settings and admin projection.

Old OpenList paths, `115_open`, models, and report parsers remain readable for history. Creation, confirmation, retry, HTTP transport, and capability probing are retired with explicit errors; startup does not replay them. `scripts/powerlist_contract_smoke.py` refuses execution before reading configuration or accessing files/network. It only retains historical report parsing helpers.

## Verification

Run from the repository root with Python 3.12:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q -o addopts='' tests/unit/netdisk_rapid tests/integration/test_netdisk_rapid_fake_server.py tests/contract/test_netdisk_rapid_e2e_contract.py --tb=short
```

The integration tests use the real admin router, default nine-source registry, workers, executor, spool, and writer. Only external HTTP/SDK/OSS boundaries use synthetic fixtures.

On 2026-10-25, the user-authorized sandbox run completed real transfers from all nine sources through the management API with the default Python execution chain and empty OpenList configuration. Every sample returned `target_hash_rapid`; the same photo resolved to one verified file in the dedicated 115 `test` directory. Aliyun used a trusted SHA1 and two small ranges without a full download; the other eight successful executions streamed the original once. A separate local random-content fixture returned `target_native_upload` through real 115/OSS with one source read. Originals and deliveries remain present, managed copies are cleaned, and spool content is empty. Cloud189 also resumed by verifying an already persisted target receipt without rereading or uploading.

The local PikPak download route required a temporary Surge rule to use an existing proxy; the rule was removed after acceptance, and project proxy settings were unchanged. Deployment still needs network access to PikPak original download hosts. Exact regression counts, protocol evidence, and the final nine-source verification are in the acceptance record.

See [operating semantics](../../docs/superpowers/netdisk-rapid.md) and the [implementation/acceptance record](../../docs/superpowers/verification/2026-10-25-python-rapid.md).
