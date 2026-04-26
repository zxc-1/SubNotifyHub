from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from domain.tmdb_match.autopick_rules import SHARE_FLOW_BLOCK_RULE_MATRIX, SHARE_FLOW_HOTSPOT_CHECKLIST

HOTSPOT_SCORECARD: dict[str, dict[str, Any]] = {
    "tmdb_autopick_share_flow": {
        **SHARE_FLOW_HOTSPOT_CHECKLIST,
        "rules": list(SHARE_FLOW_BLOCK_RULE_MATRIX),
    }
}


def hotspot_payload(hotspot: str) -> dict[str, Any]:
    try:
        return HOTSPOT_SCORECARD[hotspot]
    except KeyError as exc:
        raise KeyError(f"未知 hotspot: {hotspot}") from exc


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="输出最小热点治理 scorecard。")
    subparsers = parser.add_subparsers(dest="command", required=True)

    emit = subparsers.add_parser("emit")
    emit.add_argument("hotspot", nargs="?", default="tmdb_autopick_share_flow")

    emit_all = subparsers.add_parser("emit-all")
    emit_all.add_argument("--pretty", action="store_true")
    return parser.parse_args(argv)


def _print_json(payload: Any, *, pretty: bool = True) -> None:
    indent = 2 if pretty else None
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=indent, sort_keys=True))
    sys.stdout.write("\n")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv or sys.argv[1:])
    if args.command == "emit":
        _print_json(hotspot_payload(args.hotspot))
        return 0
    if args.command == "emit-all":
        _print_json(HOTSPOT_SCORECARD, pretty=bool(args.pretty))
        return 0
    raise AssertionError(f"未知命令: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
