"""Pre-pack sanity checks that catch structure bugs AST won't.

Run:
  python -m tools.prepack_check

This is intentionally lightweight and focused on API surface expected by routes.
"""

from __future__ import annotations

import importlib
import sys


REQUIRED_ATTRS = {
    # admin crawler routes rely on these methods
    "services.crawler.usecases:CrawlerAdminUsecase": [
        "items",
        "meta",
        "deliver_item",
        "tasks",
        "status",
        "health",
        "home_json",
        "config_get",
        "config_update",
        "logs",
        "item_detail",
        "retry_task",
        "retry_failed",
        "cover",
        "cleanup",
        "run_once",
        "validate_cron",
        "list_subscriptions",
        "update_subscription",
        "delete_subscription",
        "test_115",
        "test_cd2",
        "subscribe",

    ],
}


def _resolve(sym: str):
    mod_name, obj_name = sym.split(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, obj_name)


def main(argv: list[str] | None = None) -> int:
    missing: list[str] = []
    for sym, attrs in REQUIRED_ATTRS.items():
        try:
            obj = _resolve(sym)
        except Exception as e:
            missing.append(f"{sym} (import failed: {type(e).__name__}: {e})")
            continue
        for a in attrs:
            if not hasattr(obj, a):
                missing.append(f"{sym}.{a}")
    if missing:
        print("[prepack_check] FAILED. Missing required attributes:")
        for x in missing:
            print("  -", x)
        return 2
    print("[prepack_check] OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
