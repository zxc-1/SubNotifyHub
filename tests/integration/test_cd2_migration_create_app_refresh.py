"""create_app() 启动编排回归：cd2 迁移后单例必须刷新。

背景
----
``forward_bridge/auth.py`` 在 *import 期* 执行 ``get_retry_config(...)``，
该调用内部触发 ``get_settings()``，于是 ``create_app()`` 的 import 链
（admin.routes -> ... -> forward_bridge.auth）会在 ``create_app()`` 函数体
运行之前就用迁移前的 .env 构建并缓存全局 Settings 单例。

随后 ``create_app()`` 才运行 ``migrate_cd2_overrides_to_env()`` 把 cd2 写进
.env；但首次 ``get_settings()`` 因单例非空直接返回陈旧实例，导致配置页读到
空 cd2（迁移“看起来没生效”）。

本测试模拟该时序：先构建一个不含 cd2 的陈旧单例，再让 create_app() 执行
迁移，断言迁移后 get_settings() 能读到迁移值（单例已刷新）。
"""

from __future__ import annotations

import json

from core.bootstrap import create_app
from core.runtime_env import get_env_path
from core.storage import load_env_file
from settings.runtime import get_settings


def _write_overrides(path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def test_create_app_refreshes_settings_after_cd2_migration(tmp_path, monkeypatch) -> None:
    overrides_path = tmp_path / "crawler_overrides.json"
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(overrides_path))
    _write_overrides(
        overrides_path,
        {
            "deliver_cd2": {
                "enabled": True,
                "base_url": "http://migrated-cd2:19798",
                "save_path": "/migrated/movies",
                "mode": "grpc",
            }
        },
    )

    # 模拟 import 期副作用：在迁移之前已用（无 cd2 的）.env 构建并缓存全局单例。
    stale = get_settings()
    assert str(getattr(stale, "CRAWLER_DELIVER_CD2_BASE_URL", "") or "") == ""

    # create_app() 内部执行 cd2 迁移：应在迁移后刷新单例。
    create_app()

    # 迁移确实写进了 .env。
    env_after = load_env_file(get_env_path())
    assert env_after.get("CRAWLER_DELIVER_CD2_BASE_URL") == "http://migrated-cd2:19798"

    # 关键断言：迁移后全局 settings 反映迁移值（单例已刷新，非陈旧实例）。
    s = get_settings()
    assert str(s.CRAWLER_DELIVER_CD2_BASE_URL) == "http://migrated-cd2:19798"
    assert str(s.CRAWLER_SAVE_PATH_CD2) == "/migrated/movies"
    assert str(s.CRAWLER_DELIVER_CD2_MODE) == "grpc"
    assert bool(s.CRAWLER_DELIVER_CD2_ENABLED) is True
