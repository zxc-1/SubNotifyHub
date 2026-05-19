# Netdisk Rapid

`services.netdisk_rapid` is an isolated async-ready package for native-capability-first netdisk share transfer experiments.

## Boundary decisions

- Network-facing seams are async: usecase orchestration, native probes, same-provider receive, OpenList source/fallback, HTTP range reads, 115 target strategies, and upload fallback.
- Pure records, in-memory task/material/probe/proof/link caches, provider detection, and temporary resource status helpers remain synchronous.
- V1.2 temporary resources are only represented as explicit records and registry/cleanup hooks here. Durable ownership, crash recovery, scheduler integration, and production cleanup jobs are deferred to a separate integration plan.
- This package does not wire API/UI/settings/runtime integration and does not modify existing `services/cloud115` or admin routes.
