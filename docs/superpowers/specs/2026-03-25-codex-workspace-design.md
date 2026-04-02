# SubNotifyHub Codex Workspace Design

Date: 2026-03-25

## Goals
- Build a repo-local `.codex` workspace that fits this machine and this repository without copying private global secrets.
- Keep the default mode efficient for solo development while preserving explicit brakes for risky operations through profiles and project rules.
- Reuse global model and MCP capabilities when available, but document graceful fallbacks when those capabilities are missing.
- Add lightweight routing, role-based subagents, and project-specific delivery guidance for a large Python codebase.

## Non-Goals
- Replacing the root `AGENTS.md` or duplicating all global instructions into `.codex`.
- Hardcoding provider secrets, MCP tokens, or machine-private endpoints inside the repository.
- Building a heavy approval-gated workflow for every small task.

## Options Considered
1. Minimal config only: cheap to maintain, but too weak for a large repo with many modules and tests.
2. Balanced workspace (recommended): repo-local skeleton plus project-specific rules and lightweight workflows.
3. Heavy process stack: stronger governance, but too much ceremony for solo day-to-day use.

## Architecture
- `.codex/config.toml`: main entry, profiles, stable feature flags, role registration, and main-agent instructions.
- `.codex/AGENTS.md`: project-local execution rules for `SubNotifyHub`, including validation commands and risky areas.
- `.codex/agents/*.toml`: `explorer`, `worker`, and `reviewer` role configs with clear boundaries.
- `.codex/workflows/*.md`: lightweight route and stage definitions, borrowing the useful parts of complexity routing and phased delivery.
- `.codex/skills/project-delivery/SKILL.md`: project-specific delivery skill that maps domains, tests, and verification behavior.
- `docs/superpowers/specs/` and `docs/superpowers/plans/`: durable design and plan artifacts for complex tasks.

## Key Decisions
- Default mode uses `workspace-write` with `approval_policy = "never"` for solo velocity, but destructive or production-adjacent actions still require plain-text user confirmation.
- Only stable or currently supported features are enabled. Removed or drifting flags such as `collaboration_modes` and `responses_websockets_v2` are intentionally excluded.
- Subagents are limited to three roles and a shallow hierarchy: read-only exploration, bounded implementation, and read-only review.
- Global model provider and MCP server connections remain in `~/.codex/config.toml`; the repo config documents dependencies and fallback behavior instead of duplicating them.
- Python execution conventions follow the repository's proven path: prefer `.venv/bin/python3.12` with `PYTHONPATH=.`, fall back to `python3` only when needed.

## Profiles
- Default: efficient solo development, `workspace-write`, `approval_policy = "never"`, medium reasoning.
- `review`: read-only, higher reasoning, for analysis and code review.
- `safe`: `workspace-write` plus `approval_policy = "on-request"` for tasks that need a tighter leash.
- `deep`: same write scope as default, but higher reasoning for difficult refactors or investigations.
- `unlocked`: explicit `danger-full-access` profile for exceptional situations only.

## Risks & Mitigations
- Codex feature drift: only keep flags observed in the local `codex-cli 0.116.0-alpha.10` feature list.
- Hidden dependency on global MCPs: document the dependency and fallback path in `.codex/README.md`.
- Over-parallelization in a large repo: keep `max_threads = 3` and `max_depth = 1`.
- Workflow bloat: use a four-stage model (`Discover`, `Plan`, `Execute`, `Verify`) instead of a heavier gate at every step.

## Validation Plan
- Parse `.codex/config.toml` and `agents/*.toml` with Python `tomllib`.
- Review directory structure to ensure every referenced file exists.
- Manually inspect the generated README, local AGENTS file, workflows, and skill for internal consistency.

## Rollback
- Remove the `.codex/` directory and the new plan/spec files if the workspace proves noisy or incompatible.
- Keep global `~/.codex/config.toml` untouched so rollback is local to this repository.
