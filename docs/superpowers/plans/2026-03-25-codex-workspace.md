# SubNotifyHub Codex Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a balanced repo-local `.codex` workspace for `SubNotifyHub` that works with the current machine, current Codex CLI, and this repository's Python-first workflow.

**Architecture:** Keep provider credentials and MCP connections global, while storing repo-specific workflow rules, subagent roles, and delivery guidance in `.codex/`. Add lightweight specs and plans under `docs/superpowers/` for complex tasks.

**Tech Stack:** Codex CLI, TOML, Markdown, Python 3.12, pytest, ruff

---

### Task 1: Record the workspace design

**Files:**
- Create: `docs/superpowers/specs/2026-03-25-codex-workspace-design.md`

- [x] **Step 1: Summarize goals, non-goals, options, and architecture**
- [x] **Step 2: Record profile strategy, risks, and validation plan**
- [x] **Step 3: Save the design document in `docs/superpowers/specs/`**

### Task 2: Create the `.codex` workspace skeleton

**Files:**
- Create: `.codex/README.md`
- Create: `.codex/config.toml`
- Create: `.codex/AGENTS.md`
- Create: `.codex/agents/explorer.toml`
- Create: `.codex/agents/worker.toml`
- Create: `.codex/agents/reviewer.toml`
- Create: `.codex/workflows/route.md`
- Create: `.codex/workflows/stages.md`
- Create: `.codex/skills/project-delivery/SKILL.md`

- [x] **Step 1: Create the `.codex` directory tree**
- [x] **Step 2: Write the main config with supported feature flags and profiles**
- [x] **Step 3: Write project-local rules, subagent configs, workflows, and the project skill**

### Task 3: Align the workspace with project verification habits

**Files:**
- Modify: `.codex/AGENTS.md`
- Modify: `.codex/skills/project-delivery/SKILL.md`
- Reference: `pyproject.toml`
- Reference: `pytest.ini`

- [x] **Step 1: Encode Python 3.12, `.venv`, `pytest`, and `ruff` conventions**
- [x] **Step 2: Map common domains to likely code and test locations**
- [x] **Step 3: Document when to create design and plan artifacts**

### Task 4: Validate and summarize the workspace

**Files:**
- Verify: `.codex/config.toml`
- Verify: `.codex/agents/explorer.toml`
- Verify: `.codex/agents/worker.toml`
- Verify: `.codex/agents/reviewer.toml`

- [x] **Step 1: Parse all TOML files with Python `tomllib`**
- [x] **Step 2: List the generated `.codex` structure**
- [x] **Step 3: Summarize directory responsibilities and usage notes for the user**
