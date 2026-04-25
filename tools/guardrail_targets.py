"""共享 strict hotspot 真相源。"""

from __future__ import annotations

import argparse
import sys
from pathlib import PurePosixPath
from typing import Sequence

STRICT_HOTSPOT_PATHS = (
    "tg_bot/features/cloud115",
    "tg_bot/features/share/callbacks.py",
    "douban_hotlist",
    "crawler/config.py",
    "services/crawler/usecases.py",
    "crawler/pipeline/run_job.py",
    "crawler/service_loops.py",
    "crawler/service.py",
    "crawler/subscriptions/loop.py",
    "tg_bot/features/hdhive/action_discovery.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/infra/telegram_api.py",
    "services/dedup/services/scanner.py",
    "services/dedup/factory.py",
    "integrations/cd2_client.py",
    "integrations/cloud115/client.py",
    "api/webhook.py",
    "core/logging/logging_setup.py",
    "core/middleware/response_envelope.py",
    "application/usecases/share_resolver",
    "integrations/share115",
    "notifier/mediahelp/format.py",
    "notifier/notifiers/aggregator.py",
    "notifier/telegram",
    "notifier/worker.py",
    "services/tgbot/usecases.py",
)

R1_TG_ENTRY_OWNER_WRITE_SET = (
    "tg_bot/app/router.py",
    "tg_bot/app/dispatcher.py",
    "tg_bot/app/dispatch_message.py",
    "tg_bot/app/feature_registry.py",
    "tg_bot/app/url_handler_registry.py",
    "tg_bot/common/parser.py",
    "tg_bot/features/share/service.py",
    "tg_bot/features/share/callback_compat.py",
)

R1_TG_ENTRY_EXCLUDED_PATHS = (
    "tg_bot/features/cloud115/__init__.py",
    "tg_bot/features/cloud115/service.py",
    "tg_bot/features/cloud115/offline_file_confirm.py",
    "tg_bot/app/parse_urls.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/features/share/callbacks.py",
)


def _normalize_relpath(raw_path: str) -> str:
    return str(PurePosixPath(str(raw_path).strip())).lstrip("./")


def _matches_hotspot(path: str, hotspot: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized == hotspot or normalized.startswith(f"{hotspot}/")


def touches_strict_hotspots(paths: Sequence[str]) -> bool:
    return any(_matches_hotspot(path, hotspot) for path in paths for hotspot in STRICT_HOTSPOT_PATHS)


def run_strict_modularity() -> int:
    from tools import check_modularity

    return check_modularity.main(["--paths", *STRICT_HOTSPOT_PATHS])


def run_pre_commit_modularity(paths: Sequence[str]) -> int:
    if not paths:
        return run_strict_modularity()
    if not touches_strict_hotspots(paths):
        return 0
    return run_strict_modularity()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Resolve shared guardrail target commands.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check-modularity", help="Run strict hotspot modularity on the shared registry.")

    pre_commit = subparsers.add_parser(
        "pre-commit-check-modularity",
        help="Run strict hotspot modularity when staged files touch the shared registry.",
    )
    pre_commit.add_argument("paths", nargs="*")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args([] if argv is None else argv)
    if args.command == "check-modularity":
        return run_strict_modularity()
    if args.command == "pre-commit-check-modularity":
        return run_pre_commit_modularity(args.paths)
    raise ValueError(f"Unsupported guardrail target command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
