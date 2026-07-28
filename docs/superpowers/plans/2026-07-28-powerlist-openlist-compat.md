# PowerList OpenList Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and deploy a local-only PowerList image that preserves legacy OpenList Aliyun, Baidu, Quark, and 115 storages without requiring new Aliyun Web credentials or a Baidu Cookie.

**Architecture:** Patch pinned PowerList commit `addd657fce345041d628a2cc560c5c2fa21613be` in an isolated checkout. Legacy Aliyun and Baidu records take narrow fallback branches, while complete PowerList records retain the upstream behavior. Add the missing token-model migration, package the audited commit as a reproducible patch, then perform a single-instance cutover with token-aware rollback.

**Tech Stack:** Go 1.26.4, Docker BuildKit, SQLite, Docker Compose, POSIX shell, SubNotifyHub PowerList contract smoke.

## Global Constraints

- Do not publish the compatibility image to Docker Hub or another registry.
- Keep exactly one persistent file-list container named `openlist`.
- Preserve all six existing storage `id/driver/mount_path/status` tuples.
- Do not output or commit storage addition, Cookie, access token, refresh token, or file listing names.
- Run RED before each production change and retain fresh RED/GREEN evidence.
- Build only from upstream commit `addd657fce345041d628a2cc560c5c2fa21613be`.
- Keep `/Users/dala/Desktop/emby-orbstack/openlist_data` untouched except for an explicitly authorized token reconciliation.
- Keep `subnotifyhub` in its pre-task stopped state.

---

### Task 1: Establish the isolated PowerList baseline

**Files:**
- Read: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/AGENTS.md`
- Read: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/go.mod`
- Read: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/Dockerfile`

**Interfaces:**
- Consumes: pinned upstream Git commit.
- Produces: clean branch `snh/openlist-compat` and baseline test output.

- [ ] Verify `git rev-parse HEAD` equals the pinned commit and `git status --short` is empty.
- [ ] Pull `golang:1.26.4-alpine` and run the three target package tests in a disposable builder container.
- [ ] Record existing failures without modifying production code; stop if the baseline cannot compile for reasons unrelated to the compatibility work.

### Task 2: Add Aliyun legacy Open API fallback

**Files:**
- Create: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/drivers/aliyundrive_open/driver_test.go`
- Modify: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/drivers/aliyundrive_open/driver.go`
- Modify: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/drivers/aliyundrive_open/meta.go`

**Interfaces:**
- Produces: `usesLegacyOpenAPIInit() bool` and `initLegacyOpenAPI(context.Context) error`.

- [ ] Add table tests proving missing `account_id` or `refresh_token2` selects legacy mode, while both values present select the unchanged PowerList mode.
- [ ] Run `go test ./drivers/aliyundrive_open -run Legacy -count=1` and verify RED because the selector does not exist.
- [ ] Implement the selector, make the two Web-account fields optional in metadata, and route `Init` to the legacy Open API flow before any Web-token request.
- [ ] Decode legacy `AccessToken` when `access_token` is absent; keep the modern key authoritative when both exist.
- [ ] Run the same test and the full package test; both must be GREEN.
- [ ] Commit with Conventional Commit title `fix(aliyun): preserve legacy open api storage`.

### Task 3: Add Baidu OAuth-only fallback

**Files:**
- Create: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/drivers/baidu_netdisk/driver_test.go`
- Modify: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/drivers/baidu_netdisk/driver.go`
- Modify: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/drivers/baidu_netdisk/meta.go`

**Interfaces:**
- Produces: `usesCookieExtensions() bool`.

- [ ] Add tests proving blank/whitespace Cookie preserves OAuth-only mode and a nonblank Cookie retains the upstream verification/temp-directory path.
- [ ] Run `go test ./drivers/baidu_netdisk -run CookieExtensions -count=1` and verify RED.
- [ ] Implement the selector, make Cookie optional in metadata, and return after OAuth user-info initialization when the selector is false.
- [ ] Decode legacy `AccessToken` when `access_token` is absent; keep the modern key authoritative when both exist.
- [ ] Run the same test and the full package test; both must be GREEN.
- [ ] Commit with title `fix(baidu): preserve oauth-only storage`.

### Task 4: Migrate the token model

**Files:**
- Create: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/internal/db/db_test.go`
- Modify: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_src/internal/db/db.go`

**Interfaces:**
- Produces: `migrationModels() []interface{}` consumed directly by `Init`.

- [ ] Add a test that inspects `migrationModels` and requires exactly one `model.Token` entry.
- [ ] Run `go test ./internal/db -run MigrationModelsIncludeToken -count=1` and verify RED.
- [ ] Extract the current AutoMigrate model list into `migrationModels`, add `new(model.Token)`, and make `Init` pass the returned slice to AutoMigrate.
- [ ] Run the focused and full package tests; both must be GREEN.
- [ ] Commit with title `fix(db): migrate token records`.

### Task 5: Package and build the local image

**Files:**
- Create: `deploy/powerlist_compat/README.md`
- Create: `deploy/powerlist_compat/upstream.env`
- Create: `deploy/powerlist_compat/build_local.sh`
- Create: `deploy/powerlist_compat/0001-powerlist-openlist-compat.patch`

**Interfaces:**
- Produces: local image `subnotifyhub/powerlist-compat:addd657-v1` and an image ID evidence file.

- [ ] Export all PowerList compatibility commits as one patch and verify it applies cleanly to the pinned upstream commit in a disposable checkout.
- [ ] Write `build_local.sh` to reject a wrong upstream HEAD, run the three target package tests inside Docker, build the local image, and print only tag/image ID/version.
- [ ] Run `shellcheck` when available and `sh -n` unconditionally.
- [ ] Execute the build and verify `/opt/openlist/openlist version` reports the pinned upstream commit plus the local compatibility commit metadata.
- [ ] Commit the packaging files in SubNotifyHub.

### Task 6: Perform token-aware single-instance cutover

**Files:**
- Modify: `/Users/dala/Desktop/emby-orbstack/docker-compose.yaml`
- Create runtime data: `/Users/dala/Desktop/emby-orbstack/powerlist_compat_data/`
- Preserve: `/Users/dala/Desktop/emby-orbstack/openlist_data/`

**Interfaces:**
- Consumes: local image, migration baseline, fixed OpenList rollback digest.
- Produces: one running `openlist` container on the compatibility image.

- [ ] Recreate a fresh candidate directory from the currently healthy `openlist_data`; never reuse `powerlist_data` from the failed stock-image trial.
- [ ] Stop the single OpenList container, copy data, verify checksum equality, and update only image/data-mount lines in Compose.
- [ ] Start the compatibility image and verify image ID, mounts, version, startup logs, `x_tokens`, and the complete PowerList driver set.
- [ ] Run the safe snapshot and require the original six storage tuples to match exactly.
- [ ] Run a sanitized `/115网盘` list request without outputting names or links.
- [ ] If any gate fails, stop the compatibility image and reconcile only rotated token fields back into `openlist_data` before fixed-digest rollback.

### Task 7: Close the migration

**Files:**
- Create: `/Users/dala/Desktop/emby-orbstack/.powerlist-compat-rollback-retain-until`
- Remove runtime evidence: `/tmp/subnotifyhub-powerlist-migration-20260727/` only after successful release.

**Interfaces:**
- Produces: retained rollback baseline and clean repositories.

- [ ] Record a 14-day retention deadline for `openlist_data` and keep failed-trial data until separately authorized for deletion.
- [ ] Run PowerList contract verify, Compose single-instance checks, relevant SubNotifyHub tests, `git diff --check`, and repository cleanup.
- [ ] Confirm no secret-bearing evidence remains outside the permission-700 migration directory, then remove that exact directory.
- [ ] Report local image ID, test counts, final container state, retained paths, and remaining limitation that Baidu share transfer still requires Cookie.
