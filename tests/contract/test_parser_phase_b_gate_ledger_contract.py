from pathlib import Path


def test_parser_phase_b_gate_unlock_record_exists_and_has_required_fields() -> None:
    content = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    anchor = content.index("### phase-b-parser-gate-unlock")
    tail = content[anchor:]
    next_h3 = tail.find("\n### ", len("### phase-b-parser-gate-unlock"))
    next_h2 = tail.find("\n## ", len("### phase-b-parser-gate-unlock"))
    next_heading_candidates = [idx for idx in (next_h3, next_h2) if idx != -1]
    next_heading = min(next_heading_candidates) if next_heading_candidates else -1
    section = tail if next_heading == -1 else tail[:next_heading]

    owner_line = next(line for line in section.splitlines() if line.startswith("- owner code write set:"))
    ancillary_line = next(line for line in section.splitlines() if line.startswith("- ancillary write set:"))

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

    for evidence in (
        "tests/contract/test_parser_phase_b_gate_contract.py",
        "tests/contract/test_parser_phase_b_gate_ledger_contract.py",
        "tests/unit/tg_bot/test_parser_corpus.py",
        "tests/unit/test_share115_parse.py",
        "tests/unit/test_hint_text_raw_and_tv_hint.py",
        "tests/unit/test_common_message_normalizer_live_owner_pr126.py",
        "tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py",
        "tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py",
    ):
        assert evidence in section

    for forbidden in (
        "tg_bot/app/dispatcher.py",
        "tg_bot/app/type_decision.py",
        "tg_bot/app/handlers_cloud115.py",
        "tg_bot/features/type_hub/type_hub_usecase.py",
        "tg_bot/features/share/",
    ):
        assert forbidden not in owner_line
        assert forbidden not in ancillary_line
