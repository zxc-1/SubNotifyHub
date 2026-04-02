"""Build Next-Router-State-Tree for HDHive routes.

Hdhive is a Next.js App Router app. Some deployments validate the
`Next-Router-State-Tree` header for Server Actions.

We keep this module tiny and dependency-free so it can be reused by:
- action discovery probes
- generic Server Action client calls

Logging is handled by callers.
"""

from __future__ import annotations

import json
from urllib.parse import quote


def build_router_state_tree_for_path(path: str) -> str:
    """Best-effort router tree for a given path.

    Supported (observed in HAR):
      - /resource/<pan>/<slug>
      - /resource/<slug>

    For other paths, returns empty string (caller may omit the header).

    NOTE: Keep parentheses unescaped (safe includes "()").
    """

    p = (path or "").split("?", 1)[0].strip()
    if not p.startswith("/"):
        p = "/" + p

    seg = [s for s in p.strip("/").split("/") if s]

    # /resource/<pan>/<slug>
    if len(seg) == 3 and seg[0] == "resource":
        pan = seg[1]
        slug = seg[2]
        tree = [
            "",
            {
                "children": [
                    "(no-layout)",
                    {
                        "children": [
                            "resource",
                            {
                                "children": [
                                    pan,
                                    {
                                        "children": [
                                            ["slug", slug, "d"],
                                            {"children": ["__PAGE__", {}, None, None]},
                                            None,
                                            None,
                                        ]
                                    },
                                    None,
                                    None,
                                ]
                            },
                            None,
                            None,
                        ]
                    },
                    None,
                    None,
                ]
            },
            None,
            None,
            True,
        ]
        raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False)
        return quote(raw, safe="()")

    # /resource/<slug>
    if len(seg) == 2 and seg[0] == "resource":
        slug = seg[1]
        tree = [
            "",
            {
                "children": [
                    "(no-layout)",
                    {
                        "children": [
                            "resource",
                            {
                                "children": [
                                    ["slug", slug, "d"],
                                    {"children": ["__PAGE__", {}, None, None]},
                                    None,
                                    None,
                                ]
                            },
                            None,
                            None,
                        ]
                    },
                    None,
                    None,
                ]
            },
            None,
            None,
            True,
        ]
        raw = json.dumps(tree, separators=(",", ":"), ensure_ascii=False)
        return quote(raw, safe="()")

    return ""
