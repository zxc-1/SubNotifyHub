from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXCEPTION_HANDLING_DOC = PROJECT_ROOT / "docs" / "EXCEPTION_HANDLING.md"
BASELINE_PATH = PROJECT_ROOT / "tools" / "baselines" / "broad_exception_paths.txt"


def test_exception_handling_doc_declares_three_policy_tiers() -> None:
    text = EXCEPTION_HANDLING_DOC.read_text(encoding="utf-8")

    assert "fail-fast" in text
    assert "degrade-with-log" in text
    assert "best-effort" in text


def test_exception_handling_doc_locks_key_runtime_path_policy_mapping() -> None:
    text = EXCEPTION_HANDLING_DOC.read_text(encoding="utf-8")

    for required_mapping in (
        "启动链路=fail-fast",
        "配置保存=fail-fast",
        "认证=fail-fast",
        "缓存=degrade-with-log",
        "UI 辅助=best-effort",
        "parser 纯辅助路径=degrade-with-log",
    ):
        assert required_mapping in text


def test_exception_handling_doc_marks_no_new_bare_except_exception_paths() -> None:
    text = EXCEPTION_HANDLING_DOC.read_text(encoding="utf-8")

    assert "不允许新增裸 `except Exception`" in text
    assert "bootstrap/" in text
    assert "admin/routes_config.py" in text
    assert "tg_bot/common/parser_share.py" in text


def test_key_paths_do_not_add_new_broad_exception_blocks() -> None:
    baseline = BASELINE_PATH.read_text(encoding="utf-8")

    assert "admin/routes_config.py::" in baseline
    assert "tg_bot/common/parser_share.py::" in baseline
