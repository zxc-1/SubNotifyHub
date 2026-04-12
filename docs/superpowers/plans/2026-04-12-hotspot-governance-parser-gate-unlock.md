# Hotspot Governance Parser Gate Unlock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Parser` 的 `Phase B` 真正收口成可验证、可回填台账、可为后续 `TG entry / Cloud115 offline entry` 开闸的正式 plan。

**Architecture:** 本计划只覆盖 parser 侧共享写集与 `phase-b-parser-gate-unlock` 证据链，不碰 `TG 分享入口链`、`Cloud115 / offline entry`、`share resolver`、`mediahelp`、`dedup` 或 `logging`。执行顺序固定为“先补 dedicated parser contract，再补稳定 `url_sets` output shape 锁，最后给 ledger 增加 dedicated gate contract 并回填 unlock 记录”，三个 task 必须串行完成。

**Tech Stack:** Python 3.12、pytest、repo-local governance docs/ledger、Telegram parser modules

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理 parser 侧共享写集：
  - `tg_bot/common/parser.py`
  - `tg_bot/common/parser_share.py`
  - `tg_bot/common/parser_commands.py`
  - `tg_bot/common/parser_urls.py`
  - `tg_bot/common/parse_models.py`
  - `tg_bot/common/message_normalizer.py`
  - `tg_bot/common/url_classifier.py`
  - `tg_bot/app/dispatch_message.py`
  - `tg_bot/app/parse_urls.py`
  - `docs/GOVERNANCE_LEDGER.md`
- 本计划明确不包含：
  - `tg_bot/features/share/*`
  - `tg_bot/app/dispatcher.py`
  - `tg_bot/app/type_decision.py`
  - `tg_bot/app/handlers_cloud115.py`
  - `tg_bot/features/type_hub/type_hub_usecase.py`
  - `application/usecases/share_resolver/*`
  - `tg_bot/features/mediahelp/*`
  - 任何 `Dedup Factory / Logging` 横切治理

## Gate 目标与解锁规则

- 这是 `Phase B` 计划，不是 `Phase C` plan。
- 本计划完成的唯一正式解锁物是 `docs/GOVERNANCE_LEDGER.md` 中的一条当前有效记录：`phase-b-parser-gate-unlock`。
- `phase-b-parser-gate-unlock` 的 `evidence link` 必须同时覆盖三类证据：
  - dedicated parser contract 锁
  - `url_sets` output shape 锁
  - ledger gate contract 锁
- 若 `docs/GOVERNANCE_LEDGER.md` 里没有 `phase-b-parser-gate-unlock`，则 [2026-04-12-hotspot-governance-tg-entry-chain-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md) 与 [2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md) 都视为未解锁，不得开工。
- `phase-b-parser-gate-unlock` 的 `owner code write set` 只允许包含 parser 侧代码文件；`ancillary write set` 只允许测试文件、`docs/GOVERNANCE_LEDGER.md` 和当前 plan 文档。
- `task-3-share-entry-workflow`、`task-4-share-entry-owner`、`task-7-cloud115-offline-submit` 与 `task-8-dispatcher-entry-thinning` 只能作为历史背景，不得代替这条 `Phase B` gate 记录。
- 若任一邻接验证失败落点扩张到 `tg_bot/app/dispatcher.py`、`tg_bot/app/type_decision.py`、`tg_bot/features/share/*`、`tg_bot/app/handlers_cloud115.py` 或 `tg_bot/features/type_hub/type_hub_usecase.py`，执行者必须立即停止，并把问题退回对应 `Phase C` plan；不得借 parser gate 之名顺手改入口链。

## 当前状态快照（2026-04-12 仓库静态核对）

| Task | 当前状态 | 当前结论 |
| --- | --- | --- |
| `Task 1` dedicated parser contract | `缺失` | 当前仓库没有独立的 parser contract 测试，而且对“URL 在前、标题在后”输入的 `hint_text_raw` 原样保留还没形成 dedicated gate 证据。 |
| `Task 2` output shape 锁 | `部分存在` | `tests/unit/tg_bot/test_parser_corpus.py`、`tests/unit/test_share115_parse.py`、`tests/unit/test_hint_text_raw_and_tv_hint.py` 已存在且可通过，但 `parse_incoming_text(...)` 对 `url_sets` 的 legacy dict 仍未形成“字段集合稳定”的显式锁。 |
| `Task 3` ledger gate unlock | `缺失` | `docs/GOVERNANCE_LEDGER.md` 目前不存在 `phase-b-parser-gate-unlock` 记录，也没有 dedicated ledger contract 去检查该记录的字段完整性。 |

## File Map

### Parser Contract

- Create: `tests/contract/test_parser_phase_b_gate_contract.py`
- Modify: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`
- Modify: `tg_bot/common/message_normalizer.py`
- Modify: `tg_bot/common/parser.py`
- Modify: `tg_bot/common/parse_models.py`
- Test: `tests/contract/test_parser_phase_b_gate_contract.py`
- Test: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`
- Neighbor test: `tests/unit/test_share115_parse.py`
- Neighbor test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`

### Parser Output Shape

- Modify: `tests/unit/tg_bot/test_parser_corpus.py`
- Modify: `tests/unit/test_share115_parse.py`
- Modify: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Modify: `tg_bot/common/parse_models.py`
- Modify: `tg_bot/common/parser.py`
- Test: `tests/unit/tg_bot/test_parser_corpus.py`
- Test: `tests/unit/test_share115_parse.py`
- Test: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Neighbor test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`

### Governance Ledger

- Modify: `docs/GOVERNANCE_LEDGER.md`
- Create: `tests/contract/test_parser_phase_b_gate_ledger_contract.py`
- Test: `tests/contract/test_parser_phase_b_gate_ledger_contract.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

### Task 1: 补 dedicated parser contract，把 `hint_text_raw` 原样保留钉成真会先红的证据

**Files:**
- Create: `tests/contract/test_parser_phase_b_gate_contract.py`
- Modify: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`
- Modify: `tg_bot/common/message_normalizer.py`
- Modify: `tg_bot/common/parser.py`
- Modify: `tg_bot/common/parse_models.py`
- Test: `tests/contract/test_parser_phase_b_gate_contract.py`
- Test: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`
- Neighbor test: `tests/unit/test_share115_parse.py`
- Neighbor test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`

- [ ] **Step 1: 先把 dedicated parser contract 测试写成失败用例**

```python
from tg_bot.common.parse_models import ParsedInboundMessage
from tg_bot.common.parser import parse_incoming_message, parse_incoming_text


def test_parser_phase_b_contract_keeps_url_first_title_after_raw_lines() -> None:
    text = "https://115cdn.com/s/demo?password=abcd\n🎥 斗牛 (2009)"
    parsed = parse_incoming_message(text)
    legacy = parse_incoming_text(text)
    assert isinstance(parsed, ParsedInboundMessage)
    assert "\n" in parsed.hint_text_raw
    assert "\n" in legacy["hint_text_raw"]


def test_parser_phase_b_contract_returns_explicit_message_model() -> None:
    result = parse_incoming_message("magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678")
    assert isinstance(result, ParsedInboundMessage)
    assert result.kind == "url_sets"
    assert result.offline_urls == ["magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678"]
```

- [ ] **Step 2: 跑 dedicated contract 与邻接 parser 回归，确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_contract.py tests/unit/test_common_message_normalizer_live_owner_pr126.py tests/unit/test_share115_parse.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
Expected: FAIL，失败点集中在 `hint_text_raw` 对“URL 在前、标题在后”输入没有保留换行，或 dedicated parser contract 文件缺失。

- [ ] **Step 3: 用最小实现把 raw hint owner 固定回 `message_normalizer.py`**

```python
def clean_hint_text_raw(text: str, *, preserve_structural_blanks: bool = False) -> str:
    ...
    for line in text.split("\n"):
        cleaned = re.sub(r"[ \t]+", " ", str(line or "")).strip()
        if cleaned:
            lines.append(cleaned)
        elif preserve_structural_blanks:
            lines.append("")
    return "\n".join(lines).strip("\n")


def extract_hint_texts(...):
    # raw path keeps structural blank lines after URL stripping, so URL-first/title-next
    # messages still preserve a visible newline in hint_text_raw.
    base_raw = url_re.sub("\n", raw)
    base_raw = tmdb_explicit_re.sub(" ", base_raw)
    base_raw = tmdb_re.sub(" ", base_raw)
    hint_text_raw = clean_hint_text_raw(base_raw, preserve_structural_blanks=True)
    ...
```

- [ ] **Step 4: 复跑 dedicated contract 与 parser 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_contract.py tests/unit/test_common_message_normalizer_live_owner_pr126.py tests/unit/test_share115_parse.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_parser_phase_b_gate_contract.py tests/unit/test_common_message_normalizer_live_owner_pr126.py tg_bot/common/message_normalizer.py tg_bot/common/parser.py tg_bot/common/parse_models.py
git commit -m "test(parser): 补齐 raw hint contract 锁"
```

### Task 2: 刷新 `url_sets` output shape 锁，把 legacy dict 字段集合钉死

**Files:**
- Modify: `tests/unit/tg_bot/test_parser_corpus.py`
- Modify: `tests/unit/test_share115_parse.py`
- Modify: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Modify: `tg_bot/common/parse_models.py`
- Modify: `tg_bot/common/parser.py`
- Test: `tests/unit/tg_bot/test_parser_corpus.py`
- Test: `tests/unit/test_share115_parse.py`
- Test: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Neighbor test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`

- [ ] **Step 1: 先把缺的 output shape 失败测试补齐**

```python
def test_parse_incoming_text_url_sets_keep_full_phase_b_shape() -> None:
    legacy = parse_incoming_text("/bind 24680 https://115.com/s/demo?password=abcd")
    assert set(legacy) == {
        "kind",
        "share_urls",
        "telegra_urls",
        "offline_urls",
        "hdhive_urls",
        "http_other_urls",
        "http_other_ctx",
        "hint_text",
        "hint_text_raw",
        "tmdb_id",
        "wp_path_id",
        "season",
    }


def test_parse_incoming_text_magnet_case_keeps_same_url_sets_shape() -> None:
    legacy = parse_incoming_text("magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678")
    assert set(legacy) == {
        "kind",
        "share_urls",
        "telegra_urls",
        "offline_urls",
        "hdhive_urls",
        "http_other_urls",
        "http_other_ctx",
        "hint_text",
        "hint_text_raw",
        "tmdb_id",
        "wp_path_id",
        "season",
    }
```

- [ ] **Step 2: 跑 output shape 回归确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
Expected: FAIL，失败点集中在 `parse_incoming_text(...)` 的 `url_sets` legacy dict 仍缺少稳定字段集合。

- [ ] **Step 3: 用最小实现收紧 parser DTO 与 legacy dict 同步口径**

```python
def to_legacy_dict(self) -> dict[str, Any]:
    out = {"kind": self.kind}
    if self.kind == "url_sets":
        out["share_urls"] = list(self.share_urls)
        out["telegra_urls"] = list(self.telegra_urls)
        out["offline_urls"] = list(self.offline_urls)
        out["hdhive_urls"] = list(self.hdhive_urls)
        out["http_other_urls"] = list(self.http_other_urls)
        out["http_other_ctx"] = dict(self.http_other_ctx)
        out["hint_text"] = self.hint_text
        out["hint_text_raw"] = self.hint_text_raw
        out["tmdb_id"] = self.tmdb_id
        out["wp_path_id"] = self.wp_path_id
        out["season"] = self.season
    return out
```

- [ ] **Step 4: 复跑 output shape 证据包**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
Expected: PASS

- [ ] **Step 5: 跑 parser 热点边界校验**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tg_bot/common/parse_models.py tg_bot/common/parser.py
git commit -m "test(parser): 刷新 output shape 锁"
```

### Task 3: 给 `phase-b-parser-gate-unlock` 补 dedicated ledger contract，再正式开闸

**Files:**
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Create: `tests/contract/test_parser_phase_b_gate_ledger_contract.py`
- Test: `tests/contract/test_parser_phase_b_gate_ledger_contract.py`
- Test: `tests/contract/test_parser_phase_b_gate_contract.py`
- Test: `tests/unit/tg_bot/test_parser_corpus.py`
- Test: `tests/unit/test_share115_parse.py`
- Test: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Test: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`
- Test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

- [ ] **Step 1: 先写 dedicated ledger contract，让 gate 记录缺失时真能先红**

```python
def test_parser_phase_b_gate_unlock_record_exists_and_has_required_fields() -> None:
    content = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    anchor = content.index("### phase-b-parser-gate-unlock")
    tail = content[anchor:]
    next_heading = tail.find("\n### ", len("### phase-b-parser-gate-unlock"))
    section = tail if next_heading == -1 else tail[:next_heading]
    for marker in (
        "approval type:",
        "approved by:",
        "approval date:",
        "owner code write set:",
        "ancillary write set:",
        "stop condition / rollback trigger:",
        "evidence link:",
    ):
        assert marker in section
    assert "tests/contract/test_parser_phase_b_gate_contract.py" in section
    assert "tests/contract/test_parser_phase_b_gate_ledger_contract.py" in section
    assert "tests/unit/tg_bot/test_parser_corpus.py" in section
    assert "tests/unit/test_share115_parse.py" in section
    assert "tests/unit/test_hint_text_raw_and_tv_hint.py" in section
    assert "tests/unit/test_common_message_normalizer_live_owner_pr126.py" in section
    assert "tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py" in section
    assert "tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py" in section
    assert "tg_bot/app/dispatcher.py" not in section
    assert "tg_bot/app/type_decision.py" not in section
    assert "tg_bot/app/handlers_cloud115.py" not in section
    assert "tg_bot/features/type_hub/type_hub_usecase.py" not in section
    assert "tg_bot/features/share/" not in section
```

- [ ] **Step 2: 跑 ledger contract，确认当前会因缺 gate record 先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_ledger_contract.py`
Expected: FAIL，失败点集中在 `phase-b-parser-gate-unlock` 记录不存在或字段不完整。

- [ ] **Step 3: 回填 `phase-b-parser-gate-unlock` 的完整字段与证据链接**

```markdown
### phase-b-parser-gate-unlock

- approval type: `Phase B unlock`
- approved by: `用户（当前线程 owner）`
- approval date: `2026-04-12`
- owner code write set: `tg_bot/common/parser.py`、`tg_bot/common/parse_models.py`、`tg_bot/common/message_normalizer.py`
- ancillary write set: `tests/contract/test_parser_phase_b_gate_contract.py`、`tests/contract/test_parser_phase_b_gate_ledger_contract.py`、`tests/unit/tg_bot/test_parser_corpus.py`、`tests/unit/test_share115_parse.py`、`tests/unit/test_hint_text_raw_and_tv_hint.py`、`tests/unit/test_common_message_normalizer_live_owner_pr126.py`、`tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`、`docs/GOVERNANCE_LEDGER.md`
- stop condition / rollback trigger: `一旦问题定位扩张到 tg_bot/app/dispatcher.py、tg_bot/app/type_decision.py、tg_bot/features/share/*、tg_bot/app/handlers_cloud115.py 或 tg_bot/features/type_hub/type_hub_usecase.py，立即停止并退回对应 Phase C plan。`
- evidence link: `2026-04-12 parser gate bundle PASS:
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_ledger_contract.py
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_contract.py
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py
  PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_common_message_normalizer_live_owner_pr126.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py
  PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py`
```

- [ ] **Step 4: 复跑 ledger contract、parser 证据包与治理文档 contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_phase_b_gate_ledger_contract.py tests/contract/test_parser_phase_b_gate_contract.py tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_common_message_normalizer_live_owner_pr126.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_parser_phase_b_gate_ledger_contract.py docs/GOVERNANCE_LEDGER.md
git commit -m "docs(governance): 解锁 parser phase b gate"
```

## Success Bar

- 当前仓库新增 dedicated parser contract：`tests/contract/test_parser_phase_b_gate_contract.py`
- 当前仓库新增 dedicated ledger contract：`tests/contract/test_parser_phase_b_gate_ledger_contract.py`
- parser contract / output shape / gate ledger 形成一组可重复执行的 `Phase B` 证据包
- `docs/GOVERNANCE_LEDGER.md` 存在一条当前有效的 `phase-b-parser-gate-unlock`
- [2026-04-12-hotspot-governance-tg-entry-chain-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md) 与 [2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-12-hotspot-governance-cloud115-offline-entry-rollout.md) 不再因 parser gate 缺失而阻塞
