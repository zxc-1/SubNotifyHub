#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.web_access_tools import dump_report
from web_access.policies import PolicyResolver


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect web_access policy and domain governance")
    parser.add_argument("--config-path", type=str, default="", help="Optional profiles.yaml override")
    parser.add_argument("--json", action="store_true", help="Emit compact JSON")
    parser.add_argument("--output", type=str, default="", help="Write report to file path")
    return parser


def build_policy_audit_report(*, config_path: str = "") -> dict[str, Any]:
    resolver = PolicyResolver(config_path=str(config_path).strip() or None)
    profiles = []
    for policy in sorted(resolver._profiles.values(), key=lambda item: item.name):  # noqa: SLF001
        profiles.append(
            {
                "name": policy.name,
                "primary_mode": policy.primary_mode,
                "allow_stealth_fallback": bool(policy.allow_stealth_fallback),
                "timeout_ms": int(policy.timeout_ms),
                "cache_policy": policy.cache_policy,
                "cache_scope": policy.cache_scope,
                "cache_posture": f"{policy.cache_policy}:{policy.cache_scope}",
                "stealth_backend": policy.stealth_backend,
                "allowed_stealth_backends": list(policy.allowed_stealth_backends),
                "owner": policy.owner,
                "notes": policy.notes,
                "circuit_breaker_threshold": int(policy.circuit_breaker_threshold),
                "circuit_breaker_cooldown_sec": int(policy.circuit_breaker_cooldown_sec),
                "runtime_hints": dict(policy.default_runtime_hints),
                "stealth_configs": {name: dict(spec) for name, spec in policy.stealth_configs.items() if spec},
            }
        )
    backend_capabilities = {name: dict(spec) for name, spec in resolver._backend_capabilities.items()}  # noqa: SLF001
    domain_rules = resolver.list_domain_rules()
    return {
        "summary": {
            "profile_count": len(profiles),
            "domain_rule_count": len(domain_rules),
            "backend_count": len(backend_capabilities),
        },
        "profiles": profiles,
        "domain_rules": domain_rules,
        "backend_capabilities": backend_capabilities,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    report = build_policy_audit_report(config_path=str(args.config_path or ""))
    dump_report(report, compact_json=bool(args.json), output_path=str(args.output or ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
