"""验证 SPA manifest 按 mtime 热失效：``pnpm build`` 后无需重启后端即可生效。

对应修复：admin/_spa_html.py 将 ``@lru_cache(maxsize=1)`` 改为以 manifest 文件
mtime(纳秒) 为键的缓存，使重新构建（mtime 变化）自动失效并重读。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import admin._spa_html as spa


def _write_manifest(path: Path, entry_file: str, *, mtime_ns: int) -> None:
    path.write_text(json.dumps({"index.html": {"file": entry_file}}), encoding="utf-8")
    os.utime(path, ns=(mtime_ns, mtime_ns))


def test_load_manifest_hot_reloads_when_rebuilt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = tmp_path / "manifest.json"
    monkeypatch.setattr(spa, "_VITE_MANIFEST", manifest)
    spa._read_manifest.cache_clear()

    _write_manifest(manifest, "assets/index-AAA.js", mtime_ns=1_000_000_000)
    first = spa._load_manifest()
    assert first is not None and first["index.html"]["file"] == "assets/index-AAA.js"

    # 模拟 pnpm build：新内容 + 新 mtime；不调用任何 cache_clear。
    _write_manifest(manifest, "assets/index-BBB.js", mtime_ns=2_000_000_000)
    second = spa._load_manifest()
    assert second is not None and second["index.html"]["file"] == "assets/index-BBB.js"


def test_load_manifest_missing_file_returns_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spa, "_VITE_MANIFEST", tmp_path / "does-not-exist.json")
    spa._read_manifest.cache_clear()
    assert spa._load_manifest() is None
