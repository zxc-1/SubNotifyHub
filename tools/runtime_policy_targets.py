from __future__ import annotations

import sys

ERROR_CLASS_MATRIX = (
    "预期降级异常",
    "兼容层兜底异常",
    "真故障异常",
)

HANDLING_SEMANTICS = (
    "fail-fast",
    "degrade-with-log",
    "best-effort",
)

ERROR_CATEGORY_MATRIX = (
    "validation",
    "network",
    "database",
    "configuration",
    "http_api",
    "integration",
    "state",
)

FAIL_FAST_BOUNDARIES = (
    "bootstrap",
    "configuration_write",
    "authentication",
    "http_api",
    "db_write",
    "plugin_bootstrap",
)

ALLOWED_BROAD_CATCH_BOUNDARIES = (
    "transport",
    "safe_context",
    "http_catch_all",
)

OWNER_GROUPS = {
    "entry / router": (
        "tg_bot handler",
        "http entry",
        "bridge router",
    ),
    "workflow / orchestrator": (
        "share workflow",
        "crawler main loop",
        "worker runtime",
    ),
    "domain policy": (
        "matching policy",
        "selection policy",
        "decision helper",
    ),
    "adapter / infrastructure": (
        "external api client",
        "plugin registry",
        "queue adapter",
    ),
    "state / persistence": (
        "repository",
        "sqlite state",
        "job store",
    ),
}

REAL_INTEGRATION_GROUPS = (
    "share-entry",
    "crawler-main-loop",
    "notifier-worker",
    "plugin-bootstrap",
    "forward-bridge",
    "netdisk-rapid",
)

INTEGRATION_LANE_MATRIX = {
    "share-entry": "pr_gate_smoke",
    "notifier-worker": "pr_gate_smoke",
    "crawler-main-loop": "main_full",
    "plugin-bootstrap": "main_full",
    "forward-bridge": "main_full",
    "netdisk-rapid": "pr_gate_smoke",
}

INTEGRATION_FILE_TARGETS = {
    "share-entry": "tests/integration/test_tg_share_entry_flow.py",
    "crawler-main-loop": "tests/integration/test_crawler_main_loop_flow.py",
    "notifier-worker": "tests/integration/test_notifier_worker_runtime_flow.py",
    "plugin-bootstrap": "tests/integration/test_plugin_bootstrap_flow.py",
    "forward-bridge": "tests/integration/test_forward_bridge_subscription_flow.py",
    "netdisk-rapid": "tests/integration/test_netdisk_rapid_fake_server.py",
}

LANE_ORDER = ("pr_gate_smoke", "main_full", "nightly_full")
LANE_GROUPS = {
    "pr_gate_smoke": (
        "share-entry",
        "notifier-worker",
        "netdisk-rapid",
    ),
    "main_full": (
        "share-entry",
        "notifier-worker",
        "crawler-main-loop",
        "plugin-bootstrap",
        "forward-bridge",
        "netdisk-rapid",
    ),
    "nightly_full": (
        "share-entry",
        "notifier-worker",
        "crawler-main-loop",
        "plugin-bootstrap",
        "forward-bridge",
        "netdisk-rapid",
    ),
}


def iter_integration_targets_for_lane(lane: str) -> tuple[str, ...]:
    if lane not in LANE_GROUPS:
        raise KeyError(lane)
    return tuple(INTEGRATION_FILE_TARGETS[group] for group in LANE_GROUPS[lane])


def _emit_integration_targets(argv: list[str]) -> int:
    if len(argv) != 1:
        print("用法: emit-integration-targets <lane>", file=sys.stderr)
        return 2
    lane = argv[0]
    try:
        targets = iter_integration_targets_for_lane(lane)
    except KeyError:
        print(f"未知 integration lane: {lane}", file=sys.stderr)
        return 2
    sys.stdout.write("\n".join(targets))
    if targets:
        sys.stdout.write("\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法: runtime_policy_targets.py emit-integration-targets <lane>", file=sys.stderr)
        return 2
    command, *rest = args
    if command == "emit-integration-targets":
        return _emit_integration_targets(rest)
    print(f"未知命令: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
