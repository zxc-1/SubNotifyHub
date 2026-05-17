from __future__ import annotations

from pathlib import Path

from core import runtime_env


def test_debug_root_defaults_to_var_debug(monkeypatch) -> None:
    monkeypatch.delenv("DEBUG_ROOT", raising=False)
    assert runtime_env.get_debug_root() == Path("var/debug")


def test_debug_browser_state_dir_defaults_under_debug_root(monkeypatch) -> None:
    monkeypatch.delenv("DEBUG_ROOT", raising=False)
    monkeypatch.delenv("CRAWLER_BROWSER_STATE_DIR", raising=False)
    path = runtime_env.get_crawler_browser_state_dir()
    assert path == Path("var/debug/crawler/browser_state")


def test_debug_baseline_dir_defaults_under_debug_root(monkeypatch) -> None:
    monkeypatch.delenv("DEBUG_ROOT", raising=False)
    monkeypatch.delenv("DEBUG_BASELINE_DIR", raising=False)
    path = runtime_env.get_debug_baseline_dir()
    assert path == Path("var/debug/baseline")
