from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SEND_PATH = ROOT / "tg_bot/infra/telegram_send_ops.py"
EDIT_PATH = ROOT / "tg_bot/infra/telegram_edit_ops.py"
MEDIA_PATH = ROOT / "tg_bot/infra/telegram_media_ops.py"
RETRY_PATH = ROOT / "tg_bot/infra/telegram_retry_ops.py"


class _Biz:
    def detail(self, *_args, **_kwargs) -> None:
        return None

    def ok(self, *_args, **_kwargs) -> None:
        return None

    def warn(self, *_args, **_kwargs) -> None:
        return None

    def fail(self, *_args, **_kwargs) -> None:
        return None


def _install_base_modules(monkeypatch) -> dict[str, ModuleType]:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    infra_pkg = ModuleType("tg_bot.infra")
    infra_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _Biz()

    modules = {
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.infra": infra_pkg,
    }
    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)
    return modules


def _load_send_ops(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    modules = _install_base_modules(monkeypatch)
    telegram_api = ModuleType("tg_bot.infra.telegram_api")
    telegram_api.TextLike = str
    telegram_api._coerce_text_and_markup = lambda text, reply_markup=None: (str(text or ""), reply_markup)
    telegram_api._split_tg_text = lambda text: [str(text or "")]

    async def _initial_call(*_args, **_kwargs):
        return {"result": {"message_id": 1}}

    telegram_api._tg_call_json_ordered = _initial_call
    telegram_api._tg_audit_max_len = lambda: 4096
    telegram_api._tg_audit_hash = lambda text: f"initial:{text}"
    telegram_api._warn_ignored_html_parse_mode = lambda: None
    telegram_api._needs_html_parse_mode = lambda text: False

    module = ModuleType("tg_bot.infra.telegram_send_ops")
    module.__file__ = str(SEND_PATH)
    module.__package__ = "tg_bot.infra"

    for name, value in {
        "tg_bot.infra.telegram_api": telegram_api,
        "tg_bot.infra.telegram_send_ops": module,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, value)

    exec(compile(SEND_PATH.read_text(encoding="utf-8"), str(SEND_PATH), "exec"), module.__dict__)
    return module, modules


def _load_edit_ops(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    modules = _install_base_modules(monkeypatch)
    telegram_api = ModuleType("tg_bot.infra.telegram_api")
    telegram_api.TextLike = str

    class _InitialEditInput:
        def __init__(self, **kwargs) -> None:
            self.kind = "initial"
            self.payload = kwargs

    telegram_api._EditMessageInput = _InitialEditInput
    telegram_api._coerce_text_and_markup = lambda text, reply_markup=None: (str(text or ""), reply_markup)
    telegram_api._needs_html_parse_mode = lambda text: False
    telegram_api._log_edit_audit = lambda *_args, **_kwargs: None

    async def _initial_send(*_args, **_kwargs):
        return None

    telegram_api.tg_send_message = _initial_send

    module = ModuleType("tg_bot.infra.telegram_edit_ops")
    module.__file__ = str(EDIT_PATH)
    module.__package__ = "tg_bot.infra"

    for name, value in {
        "tg_bot.infra.telegram_api": telegram_api,
        "tg_bot.infra.telegram_edit_ops": module,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, value)

    exec(compile(EDIT_PATH.read_text(encoding="utf-8"), str(EDIT_PATH), "exec"), module.__dict__)
    return module, modules


def _load_media_ops(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    modules = _install_base_modules(monkeypatch)
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    telegram_client = ModuleType("integrations.telegram_client")
    telegram_client.TG_CAPTION_LIMIT = 1024

    telegram_api = ModuleType("tg_bot.infra.telegram_api")
    telegram_api._tg_audit_max_len = lambda: 4096
    telegram_api._tg_audit_hash = lambda text: f"initial:{text}"
    telegram_api._warn_ignored_html_parse_mode = lambda: None

    async def _initial_call(*_args, **_kwargs):
        return {"result": {"message_id": 1}}

    telegram_api._tg_call_json_ordered = _initial_call

    module = ModuleType("tg_bot.infra.telegram_media_ops")
    module.__file__ = str(MEDIA_PATH)
    module.__package__ = "tg_bot.infra"

    for name, value in {
        "integrations": integrations_pkg,
        "integrations.telegram_client": telegram_client,
        "tg_bot.infra.telegram_api": telegram_api,
        "tg_bot.infra.telegram_media_ops": module,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, value)

    exec(compile(MEDIA_PATH.read_text(encoding="utf-8"), str(MEDIA_PATH), "exec"), module.__dict__)
    return module, modules


def _load_retry_ops(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    modules = _install_base_modules(monkeypatch)
    core_http = ModuleType("core.http")
    core_http.async_request_with_retry_json = lambda *_args, **_kwargs: None

    async def _get_http_client():
        return object()

    core_http.get_http_client = _get_http_client

    core_rate_limiter = ModuleType("core.rate_limiter")

    class _Limiter:
        async def wait(self) -> None:
            return None

    core_rate_limiter.get_telegram_limiter = lambda: _Limiter()

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    telegram_client = ModuleType("integrations.telegram_client")

    async def _initial_tg_call_json(*_args, **_kwargs):
        return {"ok": True}

    telegram_client.tg_call_json = _initial_tg_call_json
    telegram_client.tg_extract_error = lambda response, fallback="": fallback

    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    retries_module = ModuleType("settings.retries")
    retries_module.RetryCategory = SimpleNamespace(TG_API="tg_api")
    retries_module.get_retry_config = lambda _category: SimpleNamespace(max_retries=2, backoff=(0.0, 0.5), backoff_base=1.0)
    timeouts_module = ModuleType("settings.timeouts")
    timeouts_module.TimeoutCategory = SimpleNamespace(TG_API="tg_api")
    timeouts_module.get_timeout = lambda _category: 10.0
    urls_module = ModuleType("settings.urls")
    urls_module.get_telegram_api_url = lambda token, method: f"https://example.com/{token}/{method}"

    telegram_api = ModuleType("tg_bot.infra.telegram_api")
    telegram_api._resolve_token = lambda token=None: "initial-token"

    outbox_module = ModuleType("tg_bot.infra.outbox")

    class _Outbox:
        async def submit(self, _chat_id: int, fn, *, label: str):  # type: ignore[no-untyped-def]
            return await fn()

    outbox_module.OUTBOX = _Outbox()

    audit_module = ModuleType("tg_bot.infra.telegram_audit_ops")
    audit_module.throttled_tg_updates_err = lambda *_args, **_kwargs: None

    module = ModuleType("tg_bot.infra.telegram_retry_ops")
    module.__file__ = str(RETRY_PATH)
    module.__package__ = "tg_bot.infra"

    for name, value in {
        "core.http": core_http,
        "core.rate_limiter": core_rate_limiter,
        "integrations": integrations_pkg,
        "integrations.telegram_client": telegram_client,
        "settings": settings_pkg,
        "settings.retries": retries_module,
        "settings.timeouts": timeouts_module,
        "settings.urls": urls_module,
        "tg_bot.infra.telegram_api": telegram_api,
        "tg_bot.infra.outbox": outbox_module,
        "tg_bot.infra.telegram_audit_ops": audit_module,
        "tg_bot.infra.telegram_retry_ops": module,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, value)

    exec(compile(RETRY_PATH.read_text(encoding="utf-8"), str(RETRY_PATH), "exec"), module.__dict__)
    return module, modules


def test_telegram_send_ops_uses_direct_telegram_api_submodule(monkeypatch) -> None:
    module, modules = _load_send_ops(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    stale_api = SimpleNamespace(
        _coerce_text_and_markup=lambda text, reply_markup=None: ("stale", reply_markup),
        _split_tg_text=lambda text: ["stale"],
        _tg_call_json_ordered=lambda *_args, **_kwargs: None,
    )
    live_api = ModuleType("tg_bot.infra.telegram_api")
    live_api.TextLike = str
    live_api._coerce_text_and_markup = lambda text, reply_markup=None: (seen.append("live-coerce") or str(text or ""), reply_markup)
    live_api._split_tg_text = lambda text: (seen.append("live-split") or [str(text or "")])

    async def _live_call(*_args, **_kwargs):
        seen.append("live-call")
        return {"result": {"message_id": 88}}

    live_api._tg_call_json_ordered = _live_call
    modules["tg_bot.infra"].telegram_api = stale_api  # type: ignore[attr-defined]
    monkeypatch.setitem(sys_modules, "tg_bot.infra.telegram_api", live_api)

    message_id = asyncio.run(module.tg_send_message_with_token(11, "hello", token="bot-token"))

    assert seen == ["live-coerce", "live-split", "live-call"]
    assert message_id == 88


def test_telegram_edit_ops_uses_direct_telegram_api_submodule(monkeypatch) -> None:
    module, modules = _load_edit_ops(monkeypatch)
    sys_modules = __import__("sys").modules

    class _LiveEditInput:
        def __init__(self, **kwargs) -> None:
            self.kind = "live"
            self.payload = kwargs

    stale_api = SimpleNamespace(
        _coerce_text_and_markup=lambda text, reply_markup=None: ("stale", reply_markup),
        _EditMessageInput=type("StaleEditInput", (), {}),
    )
    live_api = ModuleType("tg_bot.infra.telegram_api")
    live_api.TextLike = str
    live_api._coerce_text_and_markup = lambda text, reply_markup=None: (str(text or ""), reply_markup)
    live_api._EditMessageInput = _LiveEditInput
    modules["tg_bot.infra"].telegram_api = stale_api  # type: ignore[attr-defined]
    monkeypatch.setitem(sys_modules, "tg_bot.infra.telegram_api", live_api)

    request = module.normalize_edit_input(1, 2, "hello")

    assert request.kind == "live"
    assert request.payload["chat_id"] == 1
    assert request.payload["message_id"] == 2


def test_telegram_media_ops_uses_direct_telegram_api_submodule(monkeypatch) -> None:
    module, modules = _load_media_ops(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    stale_api = SimpleNamespace(
        _tg_audit_max_len=lambda: None,
        _tg_audit_hash=lambda text: f"stale:{text}",
        _warn_ignored_html_parse_mode=lambda: None,
        _tg_call_json_ordered=lambda *_args, **_kwargs: None,
    )
    live_api = ModuleType("tg_bot.infra.telegram_api")
    live_api._tg_audit_max_len = lambda: (seen.append("live-max") or 4096)
    live_api._tg_audit_hash = lambda text: (seen.append("live-hash") or f"live:{text}")
    live_api._warn_ignored_html_parse_mode = lambda: seen.append("live-warn")

    async def _live_call(*_args, **_kwargs):
        seen.append("live-call")
        return {"result": {"message_id": 77}}

    live_api._tg_call_json_ordered = _live_call
    modules["tg_bot.infra"].telegram_api = stale_api  # type: ignore[attr-defined]
    monkeypatch.setitem(sys_modules, "tg_bot.infra.telegram_api", live_api)

    message_id = asyncio.run(module.tg_send_photo_ret(22, b"png", caption="hello"))

    assert seen == ["live-max", "live-hash", "live-call"]
    assert message_id == 77


def test_telegram_retry_ops_uses_direct_telegram_api_submodule(monkeypatch) -> None:
    module, modules = _load_retry_ops(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    async def _fake_core_tg_call_json(method, *, token, json_payload=None, timeout, max_attempts, backoff, parse_mode_fallback, log_ctx):  # type: ignore[no-untyped-def]
        seen.append(f"token:{token}")
        return {"ok": True}

    stale_api = SimpleNamespace(_resolve_token=lambda token=None: "stale-token")
    live_api = ModuleType("tg_bot.infra.telegram_api")
    live_api._resolve_token = lambda token=None: "live-token"
    modules["tg_bot.infra"].telegram_api = stale_api  # type: ignore[attr-defined]
    monkeypatch.setitem(sys_modules, "tg_bot.infra.telegram_api", live_api)
    monkeypatch.setattr(module, "core_tg_call_json", _fake_core_tg_call_json)

    asyncio.run(module.tg_call("sendMessage", {"text": "hi"}))

    assert seen == ["token:live-token"]


def test_telegram_ops_source_do_not_keep_package_root_telegram_api_imports() -> None:
    assert "from . import telegram_api as core_api" not in SEND_PATH.read_text(encoding="utf-8")
    assert "from . import telegram_api as core_api" not in EDIT_PATH.read_text(encoding="utf-8")
    assert "from . import telegram_api as core_api" not in MEDIA_PATH.read_text(encoding="utf-8")
    assert "from . import telegram_api as core_api" not in RETRY_PATH.read_text(encoding="utf-8")
