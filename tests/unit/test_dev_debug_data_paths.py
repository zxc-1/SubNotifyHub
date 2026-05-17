from __future__ import annotations

import importlib
import os
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PROJECT_ROOT / "scripts" / "dev_server.sh"


DEBUG_PATH_KEYS = {
    "DEBUG_ROOT",
    "SUBNOTIFY_DEBUG_RUN_DIR",
    "DATA_FALLBACK_ROOT",
    "CRAWLER_DB_PATH",
    "CRAWLER_PUBLIC_DB_PATH",
    "CRAWLER_COVER_DIR",
    "CRAWLER_BROWSER_STATE_DIR",
    "COVER_CACHE_DIR",
    "TG_BOT_DB_PATH",
    "TG_BOT_POLL_OFFSET_PATH",
    "WEBHOOK_OUTBOX_DB_PATH",
    "ADMIN_PASSWORD_FILE",
    "ADMIN_SESSION_SECRET_PATH",
    "ADMIN_INIT_PASSWORD_PATH",
    "ENV_PATH",
    "UI_PREFS_PATH",
    "RECENT_STORE_PATH",
    "POSTER_CACHE_DIR",
    "NOTIFIER_DEADLETTER_DIR",
    "DEDUP_DATA_DIR",
}


def _run_print_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.update(extra_env or {})
    result = subprocess.run(
        ["bash", str(SCRIPT), "--print-env"],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def test_dev_server_print_env_forces_runtime_data_under_var_debug() -> None:
    values = _run_print_env(
        {
            # 这些变量模拟误把调试进程指到正式 data/ 的历史场景；dev 入口必须覆盖掉。
            "CRAWLER_DB_PATH": str(PROJECT_ROOT / "data" / "crawler" / "crawler.db"),
            "CRAWLER_PUBLIC_DB_PATH": str(PROJECT_ROOT / "data" / "crawler" / "public.db"),
            "TG_BOT_DB_PATH": str(PROJECT_ROOT / "data" / "tg_bot.db"),
        }
    )

    missing = DEBUG_PATH_KEYS - values.keys()
    assert not missing
    debug_root = PROJECT_ROOT / "var" / "debug"
    data_root = PROJECT_ROOT / "data"

    assert Path(values["DEBUG_ROOT"]) == debug_root
    assert Path(values["SUBNOTIFY_DEBUG_RUN_DIR"]).is_relative_to(debug_root)
    for key in DEBUG_PATH_KEYS - {"DEBUG_ROOT"}:
        path = Path(values[key])
        assert path.is_absolute(), key
        assert path.is_relative_to(debug_root), (key, path)
        assert not path.is_relative_to(data_root), (key, path)

    assert values["NOTIFIER_DRY_RUN"] == "1"
    assert values["APP_ROLE"] == "all"


def test_package_json_exposes_debug_server_entry() -> None:
    package_json = (PROJECT_ROOT / "package.json").read_text(encoding="utf-8")
    assert '"dev:server": "bash scripts/dev_server.sh"' in package_json


def test_dedup_default_store_paths_follow_dedup_data_dir(monkeypatch, tmp_path) -> None:
    dedup_dir = tmp_path / "var" / "debug" / "local-run" / "dedup"
    monkeypatch.setenv("DEDUP_DATA_DIR", str(dedup_dir))

    from services.dedup.stores import monitor_log_store, operation_log, pending_queue, scan_store

    for module in (monitor_log_store, operation_log, pending_queue, scan_store):
        importlib.reload(module)

    assert operation_log.DEFAULT_DB_PATH == str(dedup_dir / "operations.db")
    assert pending_queue.DEFAULT_DB_PATH == str(dedup_dir / "pending_queue.db")
    assert scan_store.DEFAULT_DB_PATH == str(dedup_dir / "scan_history.db")
    assert monitor_log_store.DEFAULT_DB_PATH == str(dedup_dir / "monitor.db")
