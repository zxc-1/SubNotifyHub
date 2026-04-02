from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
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


def _load_usecase_with_live_copy_prefix(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    _install_cloud115_base_packages(monkeypatch)

    usecase = ModuleType("tg_bot.features.cloud115.offline_submit_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.cloud115"

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(warn_once=lambda *_a, **_k: None)

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_DUP="115dup:", C115_COPY="live-copy:")

    outmsg = ModuleType("tg_bot.common.outmsg")
    outmsg.TgOutMessage = type("FakeTgOutMessage", (), {"plain": staticmethod(lambda text: text)})

    offline_dedup_flow = ModuleType("tg_bot.features.cloud115.offline_dedup_flow")
    offline_dedup_flow.apply_dedup = object()

    flow_types = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types.Cloud115OfflineCommand = object()

    offline_prepare = ModuleType("tg_bot.features.cloud115.offline_prepare")
    offline_prepare.normalize_offline_urls = lambda urls: list(urls)
    offline_prepare.prepare_offline_command = object()

    offline_receipts = ModuleType("tg_bot.features.cloud115.offline_receipts")
    offline_receipts.build_offline_receipts = object()

    offline_submit_flow = ModuleType("tg_bot.features.cloud115.offline_submit_flow")
    offline_submit_flow.maybe_poll_submit_confirmation = object()
    offline_submit_flow.resolve_target_directory = object()
    offline_submit_flow.submit_filtered_urls = object()

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._current_dir_label = lambda: "当前目录"

    stale_templates = ModuleType("tg_bot.features.cloud115.templates")
    stale_templates._COPY_CB_PREFIX = "stale-copy:"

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
        "tg_bot.features.cloud115.templates": stale_templates,
        "tg_bot.features.cloud115.offline_submit_usecase": usecase,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, callbacks_prefixes, stale_templates


def test_cloud115_offline_submit_usecase_uses_direct_live_copy_prefix(monkeypatch) -> None:
    usecase, callbacks_prefixes, stale_templates = _load_usecase_with_live_copy_prefix(monkeypatch)

    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_DUP="115dup-new:", C115_COPY="live-copy-new:")
    stale_templates._COPY_CB_PREFIX = "stale-copy-new:"

    assert usecase.COPY_CB_PREFIX == "live-copy-new:"
    assert usecase.COPY_CB_PREFIX != stale_templates._COPY_CB_PREFIX


def test_cloud115_offline_submit_usecase_source_uses_direct_copy_prefix_helper() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.callbacks.prefixes")' in source
    assert "_copy_cb_prefix()" in source
    assert 'import_module(".templates", __package__)' not in source
