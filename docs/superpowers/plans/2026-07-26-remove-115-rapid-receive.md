# Remove 115 From Rapid Transfer

## Boundary

- 115 share URLs stay in the existing share-link workflow.
- Rapid transfer rejects 115 URLs, including explicit `/rapid` input.
- No Rapid runtime component may call the 115 `share/receive` endpoint.
- Legacy `same_provider_receive` task/status values remain readable for persisted history.

## Verification

1. Prove entry rejection, fallback exclusion, and no receiver call with focused tests.
2. Remove the provider registration, runtime wiring, execution strategy, and dedicated tests.
3. Run Rapid/TG regression tests, Ruff, `git diff --check`, and transient cleanup.
