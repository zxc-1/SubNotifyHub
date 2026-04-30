from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path


def test_share_callbacks_moves_module_proxy_helpers_into_compat_layer() -> None:
    source = Path("tg_bot/features/share/callbacks.py").read_text(encoding="utf-8")

    assert "def _share_submit_workflow_module()" not in source
    assert "def _pick_ui_module()" not in source
    assert "def __getattr__(name: str)" not in source


def test_share_callbacks_owner_uses_dependency_registry_without_compat_import() -> None:
    source = Path("tg_bot/features/share/callbacks.py").read_text(encoding="utf-8")
    forbidden = "callback" + "_compat"

    assert "from .callback_deps import build_share_callback_deps" in source
    assert forbidden not in source


def test_build_share_callback_deps_uses_direct_canonical_modules() -> None:
    source = Path("tg_bot/features/share/callback_deps.py").read_text(encoding="utf-8")

    assert "callback_compat" not in source
    assert "share_submit_workflow" in source
    assert "share_format" in source
    assert "share_signatures" in source
    assert "share_usecase" in source
    assert "share115_client" in source
    assert "command_flow" in source


def test_build_share_callback_deps_exposes_owner_runtime_dependencies() -> None:
    deps_module = importlib.import_module("tg_bot.features.share.callback_deps")
    deps = deps_module.build_share_callback_deps()

    assert deps.build_share_entry_trace is not None
    assert deps.share115_client_cls is not None
    assert deps.run_map_command is not None
    assert deps.run_unbind_command is not None


def test_share_callback_commit_stage_owner_modules_exist_and_are_lazy() -> None:
    assert importlib.util.find_spec("tg_bot.features.share.callback_commit_stages") is not None
    assert importlib.util.find_spec("tg_bot.features.share.callback_runtime") is not None


def test_share_callback_runtime_declares_stage_failure_contracts() -> None:
    runtime_module = importlib.import_module("tg_bot.features.share.callback_runtime")

    assert runtime_module.stage_policy("share115_cookie_missing").handling == "degraded_continue"
    assert runtime_module.stage_policy("share115_signature_mismatch").handling == "user_visible_fail"
    assert runtime_module.stage_policy("tmdb_detail_timeout").handling == "degraded_continue"
    assert runtime_module.stage_policy("persist_share_mapping_failed").handling == "hard_fail"
    assert runtime_module.stage_policy("persist_title_mapping_failed").handling == "degraded_continue"
    assert runtime_module.stage_policy("persist_series_mapping_failed").handling == "degraded_continue"
    assert runtime_module.stage_policy("tmdb_detail_timeout").stage == "tmdb_detail"


def test_share_callbacks_delegates_commit_stages_to_stage_owner() -> None:
    source = Path("tg_bot/features/share/callbacks.py").read_text(encoding="utf-8")

    assert "from . import callback_commit_stages" in source
    assert "callback_commit_stages.scan_share_and_compute_signature" in source
    assert "callback_commit_stages.persist_mapping_stage" in source
    assert "async with _deps().share115_client_cls()" not in source
    assert "await asyncio.to_thread(\n            _deps().upsert_mapping" not in source


def test_importing_callbacks_does_not_eagerly_import_heavy_runtime_modules() -> None:
    script = textwrap.dedent(
        """
        import importlib
        import json
        import sys

        importlib.import_module("tg_bot.features.share.callbacks")
        targets = [
            "forward_bridge.subscriptions",
            "forward_bridge.subscriptions_tasks",
            "integrations.share115.share115_client",
            "integrations.tmdb_match.client",
        ]
        print(json.dumps({name: name in sys.modules for name in targets}, sort_keys=True))
        """
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = "."
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path.cwd(),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = json.loads(result.stdout.strip().splitlines()[-1])

    assert loaded == {
        "forward_bridge.subscriptions": False,
        "forward_bridge.subscriptions_tasks": False,
        "integrations.share115.share115_client": False,
        "integrations.tmdb_match.client": False,
    }


def test_accessing_callback_prefix_via_deps_keeps_heavy_runtime_modules_unloaded() -> None:
    script = textwrap.dedent(
        """
        import importlib
        import json
        import sys

        callbacks = importlib.import_module("tg_bot.features.share.callbacks")
        callbacks._deps().cb_prefix()
        targets = [
            "forward_bridge.subscriptions",
            "forward_bridge.subscriptions_tasks",
            "integrations.share115.share115_client",
            "integrations.tmdb_match.client",
        ]
        print(json.dumps({name: name in sys.modules for name in targets}, sort_keys=True))
        """
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = "."
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path.cwd(),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = json.loads(result.stdout.strip().splitlines()[-1])

    assert loaded == {
        "forward_bridge.subscriptions": False,
        "forward_bridge.subscriptions_tasks": False,
        "integrations.share115.share115_client": False,
        "integrations.tmdb_match.client": False,
    }


def test_share_callbacks_owner_does_not_keep_cb_prefix_compat_seam() -> None:
    source = Path("tg_bot/features/share/callbacks.py").read_text(encoding="utf-8")

    assert "class _LivePrefixProxy" not in source
    assert "def _cb_prefix()" not in source
    assert "CB_PREFIX =" not in source


def test_callback_compat_keeps_legacy_live_lookup_seams() -> None:
    source = Path("tg_bot/features/share/callback_compat.py").read_text(encoding="utf-8")

    assert "def _share_submit_workflow_module()" in source
    assert "def _pick_ui_module()" in source
    assert "def __getattr__(name: str)" in source
