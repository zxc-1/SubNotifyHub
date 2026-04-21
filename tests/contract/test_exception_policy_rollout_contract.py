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
    baseline_lines = [line.strip() for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    assert all(not line.startswith("admin/routes_config.py::") for line in baseline_lines)
    assert "services/admin_config/hdhive_accounts.py::hdhive_accounts_for_ui" in baseline_lines
    assert any(line.startswith("tg_bot/common/parser_share.py::") for line in baseline_lines)
