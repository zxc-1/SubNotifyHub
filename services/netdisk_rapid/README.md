# Netdisk Rapid

`services/netdisk_rapid` is the native-capability-first core package for transferring netdisk sources into 115 targets.

## Current boundary

The package owns these contracts:

- provider detection for supported share URLs;
- native probe results and same-provider receive candidates;
- OpenList source objects and range readers;
- strict rapid and hybrid-hash material resolution;
- 115 normal/open rapid strategy request shaping;
- proof cache reads/writes;
- task, material, probe failure, link, and temporary resource audit records.

## Integration seam

Runtime integration should go through a thin factory/facade layer instead of placing rapid orchestration inside `admin/routes_cloud115.py` or `services/cloud115/usecases.py`.

The first seam is `services.netdisk_rapid.factory`:

- `build_runtime_config(settings)` reads `NETDISK_RAPID_*` settings and validates enabled transport requirements.
- `build_upload_policy(config)` converts runtime config into `UploadFallbackPolicy`.

## Sensitive data boundary

- `CLOUD115_COOKIE` is only for 115 normal HTTP headers.
- `NETDISK_RAPID_OPENLIST_TOKEN` is sensitive and must not be logged in plaintext.
- Future 115 open access/refresh tokens must be injected by an upper facade and must not be written to payloads, task records, or error messages.

## Deferred integration work

This package does not yet provide:

- a public FastAPI route;
- real 115/OpenList sandbox integration tests;
- persistent task/proof/temp-resource storage;
- temp resource cleanup scheduler or retry worker;
- dedup cleaner/scan/scheduler reuse for rapid output.

Those items must be planned separately because they can affect permissions, user data, scheduling, and real delete/move behavior.
