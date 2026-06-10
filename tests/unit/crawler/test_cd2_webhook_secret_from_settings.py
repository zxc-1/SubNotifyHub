from __future__ import annotations

import contextlib
from types import SimpleNamespace

import pytest
from fastapi.responses import JSONResponse

from api import webhook as webhook_module
from settings.all import Settings
from settings.runtime_binding import bind_settings, reset_settings


@contextlib.contextmanager
def _settings_from_env_file(env_path):
    """注入一个由指定 .env 文件构建的真实 Settings 实例。

    cd2 投递配置迁移到统一配置中心后，webhook_secret 的真相来源是 .env
    （pydantic Settings）。本回归验证：保存到 .env 的 webhook_secret 经由
    load_crawler_config 读取，CD2 回调鉴权按该 secret 工作。
    """
    settings = Settings(_env_file=str(env_path))  # type: ignore[call-arg]
    token = bind_settings(settings)
    try:
        yield
    finally:
        reset_settings(token)


def _write_secret_env(env_path, secret: str) -> None:
    env_path.write_text(f"CRAWLER_DELIVER_CD2_WEBHOOK_SECRET={secret}\n", encoding="utf-8")


@pytest.mark.asyncio
async def test_cd2_webhook_rejects_wrong_token_with_secret_from_env(tmp_path, monkeypatch):
    monkeypatch.delenv("CRAWLER_DELIVER_CD2_WEBHOOK_SECRET", raising=False)
    env_path = tmp_path / ".env"
    _write_secret_env(env_path, "hook-secret")

    request = SimpleNamespace(
        headers={"X-CD2-Token": "wrong"},
        query_params={},
        app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object())),
    )

    with _settings_from_env_file(env_path):
        response = await webhook_module.parse_webhook_request(request)

    assert isinstance(response, JSONResponse)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_cd2_webhook_accepts_matching_token_from_env(tmp_path, monkeypatch):
    monkeypatch.delenv("CRAWLER_DELIVER_CD2_WEBHOOK_SECRET", raising=False)
    env_path = tmp_path / ".env"
    _write_secret_env(env_path, "hook-secret")

    async def _json_payload() -> dict[str, str]:
        # 鉴权通过后才会解析请求体；返回非对象触发 400，证明已越过 403 鉴权门。
        return []

    request = SimpleNamespace(
        headers={"X-CD2-Token": "hook-secret"},
        query_params={},
        app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object())),
        json=_json_payload,
    )

    with _settings_from_env_file(env_path):
        response = await webhook_module.parse_webhook_request(request)

    assert isinstance(response, JSONResponse)
    # 鉴权通过（非 403）；因 body 非对象进入 400 分支。
    assert response.status_code == 400
