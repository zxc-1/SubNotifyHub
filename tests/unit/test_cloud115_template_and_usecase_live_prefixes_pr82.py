from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_PATH = ROOT / "tg_bot/features/cloud115/templates.py"
USECASE_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_usecase.py"


def _install_cloud115_base_packages(monkeypatch) -> None:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_common_pkg = ModuleType("tg_bot.common")
    tg_bot_common_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_features_pkg = ModuleType("tg_bot.features")
    tg_bot_features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", tg_bot_common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", tg_bot_features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "core", core_pkg)


def _load_templates_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType, list[dict[str, object]]]:
    _install_cloud115_base_packages(monkeypatch)

    templates = ModuleType("tg_bot.features.cloud115.templates")
    templates.__file__ = str(TEMPLATES_PATH)
    templates.__package__ = "tg_bot.features.cloud115"

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(warn_once=lambda *_a, **_k: None, detail=lambda *_a, **_k: None)

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_COPY="115copy:")

    created: list[dict[str, object]] = []

    class _SessionManager:
        def create(self, scope, *, token, chat_id, user_id, message_id, data, ttl_sec, sliding):  # type: ignore[no-untyped-def]
            created.append(
                {
                    "scope": scope,
                    "token": token,
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "message_id": message_id,
                    "data": data,
                    "ttl_sec": ttl_sec,
                    "sliding": sliding,
                }
            )

    session_manager = ModuleType("tg_bot.common.session_manager")
    session_manager.SESSION_MANAGER = _SessionManager()

    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._MAGNET_BTIH_RE = object()
    extract._canonical_ed2k = lambda url: (url, "", ())
    extract._extract_magnet_btih = lambda url: ""
    extract._short_hash = lambda value, **_kwargs: value

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "core.logging", core_logging)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", callbacks_prefixes)
    monkeypatch.setitem(sys_modules, "tg_bot.common.session_manager", session_manager)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.extract", extract)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.templates", templates)

    exec(compile(TEMPLATES_PATH.read_text(encoding="utf-8"), str(TEMPLATES_PATH), "exec"), templates.__dict__)
    return templates, callbacks_prefixes, created


def _load_usecase_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType, list[dict[str, object]]]:
    _install_cloud115_base_packages(monkeypatch)

    usecase = ModuleType("tg_bot.features.cloud115.offline_submit_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.cloud115"

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(warn_once=lambda *_a, **_k: None)

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_DUP="115dup:", C115_COPY="115copy:")

    outmsg = ModuleType("tg_bot.common.outmsg")

    class _TgOutMessage:
        def __init__(self, text: str = "") -> None:
            self.text = text

        @staticmethod
        def plain(text: str):
            return text

    outmsg.TgOutMessage = _TgOutMessage

    dedup_calls: list[dict[str, object]] = []
    offline_dedup_flow = ModuleType("tg_bot.features.cloud115.offline_dedup_flow")

    async def _apply_dedup(**kwargs):
        dedup_calls.append(kwargs)
        return SimpleNamespace(early_msgs=["stop-early"])

    offline_dedup_flow.apply_dedup = _apply_dedup

    flow_types = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Command:
        def __init__(self, *, chat_id, urls, wp_path_id_override=None, user_id=0):  # type: ignore[no-untyped-def]
            self.chat_id = chat_id
            self.urls = urls
            self.wp_path_id_override = wp_path_id_override
            self.user_id = user_id

    flow_types.Cloud115OfflineCommand = _Command

    offline_prepare = ModuleType("tg_bot.features.cloud115.offline_prepare")
    offline_prepare.normalize_offline_urls = lambda urls: list(urls)

    async def _prepare_offline_command(_command):
        return (
            SimpleNamespace(
                label="默认目录",
                cookie="cookie",
                dup_persistent=False,
                dup_window_min=15,
                dedup_result=None,
            ),
            None,
        )

    offline_prepare.prepare_offline_command = _prepare_offline_command

    offline_receipts = ModuleType("tg_bot.features.cloud115.offline_receipts")
    offline_receipts.build_offline_receipts = lambda *_a, **_k: ["ok"]

    offline_submit_flow = ModuleType("tg_bot.features.cloud115.offline_submit_flow")
    offline_submit_flow.maybe_poll_submit_confirmation = object()
    offline_submit_flow.resolve_target_directory = object()
    offline_submit_flow.submit_filtered_urls = object()

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._current_dir_label = lambda: "当前目录"

    templates = ModuleType("tg_bot.features.cloud115.templates")
    templates._COPY_CB_PREFIX = "115copy:"

    sys_modules = __import__("sys").modules
    for name, module in {
        "core.logging": core_logging,
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.common.outmsg": outmsg,
        "tg_bot.features.cloud115.offline_dedup_flow": offline_dedup_flow,
        "tg_bot.features.cloud115.flow_types": flow_types,
        "tg_bot.features.cloud115.offline_prepare": offline_prepare,
        "tg_bot.features.cloud115.offline_receipts": offline_receipts,
        "tg_bot.features.cloud115.offline_submit_flow": offline_submit_flow,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.templates": templates,
        "tg_bot.features.cloud115.offline_submit_usecase": usecase,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, callbacks_prefixes, templates, dedup_calls


def test_cloud115_templates_use_live_copy_prefix(monkeypatch) -> None:
    templates, callbacks_prefixes, created = _load_templates_with_fake_modules(monkeypatch)

    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_COPY="115copy-new:")

    assert templates.COPY_CB_PREFIX == "115copy-new:"
    assert templates._COPY_CB_PREFIX == "115copy-new:"

    keyboard = templates._copy_link_kb("https://example.com/demo", 1, 2)

    assert keyboard["inline_keyboard"][-1][0]["callback_data"].startswith("115copy-new:")
    assert created[-1]["scope"] == "115copy"


def test_cloud115_templates_source_does_not_freeze_copy_prefix() -> None:
    source = TEMPLATES_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "COPY_CB_PREFIX = CBPrefix.C115_COPY" not in source
    assert "_COPY_CB_PREFIX = COPY_CB_PREFIX" not in source


def test_cloud115_offline_submit_usecase_uses_live_prefixes(monkeypatch) -> None:
    usecase, callbacks_prefixes, templates, dedup_calls = _load_usecase_with_fake_modules(monkeypatch)

    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_DUP="115dup-new:", C115_COPY="115copy-live:")
    templates._COPY_CB_PREFIX = "115copy-new:"

    assert usecase._DUP_CB_PREFIX == "115dup-new:"
    assert usecase.COPY_CB_PREFIX == "115copy-live:"
    assert usecase.COPY_CB_PREFIX != templates._COPY_CB_PREFIX

    result = asyncio.run(
        usecase.handle_cloud115_offline(
            1,
            ["magnet:?xt=urn:btih:demo"],
            user_id=2,
        )
    )

    assert result == ["stop-early"]
    assert dedup_calls[-1]["dup_cb_prefix"] == "115dup-new:"


def test_cloud115_offline_submit_usecase_source_does_not_freeze_prefixes() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "from .templates import _COPY_CB_PREFIX" not in source
    assert "_DUP_CB_PREFIX = CBPrefix.C115_DUP" not in source
    assert "COPY_CB_PREFIX = _COPY_CB_PREFIX" not in source
    assert 'import_module(".templates", __package__)' not in source
