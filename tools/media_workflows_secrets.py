from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialize or check the native media keyring.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "check"):
        commands.add_parser(command).add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            MediaSecretVault.initialize(args.db)
        else:
            MediaSecretVault.open(args.db)
    except MediaWorkflowError as exc:
        print(f"{exc.code} {exc.message}", file=sys.stderr)
        return 1
    print(json.dumps({"configured": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
