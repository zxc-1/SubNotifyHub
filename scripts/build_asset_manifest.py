#!/usr/bin/env python3
"""Generate hashed static assets + manifest (方案 A: filename hashing).

This script:
1) removes previously generated hashed files under static/js and static/css
2) generates foo.<hash>.js/.css files
3) writes static/asset-manifest.json mapping original -> hashed

Run this before packaging/releases.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
MANIFEST_PATH = STATIC / "asset-manifest.json"


HASHED_RE = re.compile(r"\.[0-9a-f]{8,}\.(?:js|css)$")


def _hash_bytes(data: bytes) -> str:
    # 10 hex chars is plenty for cache busting.
    return hashlib.sha256(data).hexdigest()[:10]


def _clean_old_hashed_files(dir_path: Path) -> None:
    if not dir_path.exists():
        return
    for p in dir_path.glob("*.*"):
        if p.is_file() and HASHED_RE.search(p.name):
            p.unlink(missing_ok=True)


def _gen_for_dir(subdir: str, ext: str) -> dict[str, str]:
    src_dir = STATIC / subdir
    mapping: dict[str, str] = {}
    if not src_dir.exists():
        return mapping

    _clean_old_hashed_files(src_dir)

    for p in sorted(src_dir.glob(f"*.{ext}")):
        if not p.is_file():
            continue
        # Skip already hashed (in case manual copies exist)
        if HASHED_RE.search(p.name):
            continue

        data = p.read_bytes()
        h = _hash_bytes(data)
        hashed_name = f"{p.stem}.{h}{p.suffix}"  # keep original stem
        hashed_path = p.with_name(hashed_name)
        shutil.copy2(p, hashed_path)

        key = f"{subdir}/{p.name}"
        val = f"{subdir}/{hashed_name}"
        mapping[key] = val

    return mapping


def main() -> None:
    STATIC.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, str] = {}
    manifest.update(_gen_for_dir("js", "js"))
    manifest.update(_gen_for_dir("css", "css"))

    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Wrote manifest: {MANIFEST_PATH} (items={len(manifest)})")


if __name__ == "__main__":
    main()
