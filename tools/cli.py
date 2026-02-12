from __future__ import annotations

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from core.preflight_helpers import path_writable
from core.runtime_env import (
    allow_multi_worker,
    get_env_path,
    get_poster_cache_dir,
    get_recent_store_path,
    get_web_concurrency_raw,
)
from typing import Any, Dict, Iterable, List, Optional, Tuple

from settings.runtime import get_settings


@dataclass
class CheckResult:
    ok: bool
    title: str
    detail: str = ""


@safe_call(catch=(OSError, PermissionError), default=False, log_level="debug")
def _dir_writable(path: Path) -> bool:
    path.mkdir(parents=True, exist_ok=True)
    test = path / ".write_test"
    test.write_text("ok", encoding="utf-8")
    test.unlink(missing_ok=True)
    return True


def _check_path_writable(label: str, path: Path, *, is_dir: bool = False) -> CheckResult:
    ok = path_writable(path, is_dir=is_dir)
    return CheckResult(ok=ok, title=f"writable:{label}", detail=str(path))


@safe_call(catch=(TypeError, ValueError), default="<error>", log_level="debug")
def _fmt_json(v: Any) -> str:
    """安全格式化 JSON。"""
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _iter_settings_fields(s) -> Iterable[Tuple[str, Any, Any, str]]:
    """Yield (name, current_value, default_value, type_str)."""
    cls = type(s)
    fields = getattr(cls, "model_fields", {}) or {}
    for name, finfo in fields.items():
        cur = getattr(s, name, None)
        default = finfo.default
        ann = finfo.annotation
        type_str = getattr(ann, "__name__", None) or str(ann)
        yield name, cur, default, type_str


def cmd_print_config(_: argparse.Namespace) -> int:
    s = get_settings()
    rows: List[Tuple[str, str, str, str]] = []
    for name, cur, default, type_str in _iter_settings_fields(s):
        # Keep output stable & human-readable
        def _fmt(v: Any) -> str:
            if v is None:
                return "<none>"
            if isinstance(v, (list, dict)):
                return _fmt_json(v)
            return str(v)

        rows.append((name, type_str, _fmt(default), _fmt(cur)))

    # sort by name for stable output
    rows.sort(key=lambda x: x[0])
    w1 = max(len(r[0]) for r in rows) if rows else 10
    w2 = max(len(r[1]) for r in rows) if rows else 10
    w3 = min(max(len(r[2]) for r in rows), 60) if rows else 10

    print(f"{'NAME':<{w1}}  {'TYPE':<{w2}}  {'DEFAULT':<{w3}}  CURRENT")
    print("-" * (w1 + w2 + w3 + 10))
    for name, type_str, default_s, cur_s in rows:
        ds = default_s if len(default_s) <= w3 else (default_s[: (w3 - 3)] + "...")
        print(f"{name:<{w1}}  {type_str:<{w2}}  {ds:<{w3}}  {cur_s}")
    return 0


@safe_call(catch=(ImportError, ModuleNotFoundError), default=CheckResult(False, "dependency:guessit", "missing (TMDB match may degrade)"), log_level="debug")
def _check_guessit() -> CheckResult:
    """检查 guessit 依赖。"""
    import guessit  # type: ignore
    return CheckResult(True, "dependency:guessit", "ok")


def cmd_validate_config(_: argparse.Namespace) -> int:
    s = get_settings()
    results: List[CheckResult] = []

    # Optional dependency: guessit
    results.append(_check_guessit())

    # Pipeline preflight (typos fail-fast)
    try:
        from notifier.service.step_runner import preflight_validate_pipeline

        preflight_validate_pipeline()
        results.append(CheckResult(True, "pipeline:config", "ok"))
    except Exception as e:
        results.append(CheckResult(False, "pipeline:config", f"invalid: {type(e).__name__}: {e}"))

    # Storage paths
    results.extend(
        [
            _check_path_writable("admin_password_file", Path(str(getattr(s, "ADMIN_PASSWORD_FILE", "/data/admin_password.txt")))),
            _check_path_writable("admin_session_secret", Path(os.getenv("ADMIN_SESSION_SECRET_PATH", "/data/.admin_session_secret"))),
            _check_path_writable("deadletter_dir", Path(str(getattr(s, "NOTIFIER_DEADLETTER_DIR", "/data/deadletter"))), is_dir=True),
            _check_path_writable("tg_bot_db", Path(str(getattr(s, "TG_BOT_DB_PATH", "/data/tg_bot.db")))),
            _check_path_writable("tg_bot_poll_offset", Path(str(getattr(s, "TG_BOT_POLL_OFFSET_PATH", "/data/tg_bot_offset.json")))),
            _check_path_writable("ui_prefs", Path(os.getenv("UI_PREFS_PATH", "/data/ui_prefs.json"))),
                        _check_path_writable("env", get_env_path()),
            _check_path_writable("recent_store", get_recent_store_path()),
            _check_path_writable("poster_cache_dir", get_poster_cache_dir(), is_dir=True),
        ]
    )

    # Multi-worker warning (same logic as bootstrap, but do not fail by default)
    try:
        workers_env = get_web_concurrency_raw()
        workers = int(str(workers_env).strip()) if str(workers_env or "").strip() else 1
        allow_multi = allow_multi_worker()
        if workers > 1 and not allow_multi:
            results.append(CheckResult(False, "multi_worker", f"detected workers={workers}; set workers=1 or ALLOW_MULTI_WORKER=1"))
        elif workers > 1:
            results.append(CheckResult(True, "multi_worker", f"detected workers={workers} (override enabled)"))
        else:
            results.append(CheckResult(True, "multi_worker", "workers=1"))
    except Exception as e:
        results.append(CheckResult(False, "multi_worker", f"check_failed: {type(e).__name__}: {e}"))

    # Emit summary
    ok_all = all(r.ok for r in results)
    for r in results:
        status = "OK" if r.ok else "FAIL"
        detail = f" - {r.detail}" if r.detail else ""
        print(f"[{status}] {r.title}{detail}")

    return 0 if ok_all else 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="emby-notifier-cli", description="Emby notifier utility CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_print = sub.add_parser("print-config", help="Print resolved config (settings)")
    p_print.set_defaults(func=cmd_print_config)

    p_val = sub.add_parser("validate-config", help="Validate config (pipeline + storage + common pitfalls)")
    p_val.set_defaults(func=cmd_validate_config)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
