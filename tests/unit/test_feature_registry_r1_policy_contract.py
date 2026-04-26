from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tg_bot.app import feature_registry


class _WarnRecorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def warn(self, message: str, **kwargs: Any) -> None:
        self.calls.append((message, kwargs))


def test_get_feature_module_names_merges_base_extra_disabled_in_stable_order() -> None:
    settings = SimpleNamespace(
        TG_BOT_FEATURES=["feature.alpha", "feature.beta", "feature.alpha"],
        TG_BOT_FEATURES_EXTRA=["feature.gamma", "feature.beta"],
        TG_BOT_FEATURES_DISABLED=["feature.beta"],
    )

    assert feature_registry._get_feature_module_names(settings) == (
        "feature.alpha",
        "feature.gamma",
    )


def test_build_callback_routes_keeps_builtin_order_when_feature_import_fails(monkeypatch) -> None:
    recorder = _WarnRecorder()
    good_module = SimpleNamespace(
        __name__="feature.good",
        register_callbacks=lambda reg: reg.extend(["feature-route"]),
    )

    monkeypatch.setattr(
        feature_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["feature.broken", "feature.good"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(feature_registry, "biz", recorder)

    def fake_import_module(name: str):
        if name == "feature.broken":
            raise ImportError("boom")
        if name == "feature.good":
            return good_module
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr(feature_registry.importlib, "import_module", fake_import_module)

    routes = feature_registry.build_callback_routes(builtin_routes=["builtin-route"])

    assert routes == ["builtin-route", "feature-route"]
    assert recorder.calls == [
        (
            "⚠️ TG Bot 功能模块导入失败：无法 import 功能模块，将跳过该模块。建议检查模块路径是否正确以及依赖是否已安装。",
            {"模块名": "feature.broken", "exc_info": True},
        )
    ]


def test_build_command_routes_skips_register_failures_without_polluting_builtin_routes(monkeypatch) -> None:
    recorder = _WarnRecorder()
    good_command = object()
    builtin_command = object()

    def builtin_register(reg: feature_registry.CommandRegistry) -> None:
        reg.add(["builtin"], builtin_command)

    def register_good_commands(
        reg: feature_registry.CommandRegistry,
        *,
        chat_id: int,
        user_id: int,
        chat_type: str,
        args: list[str],
        arg_text: str,
    ) -> None:
        assert chat_id == 10
        assert user_id == 20
        assert chat_type == "private"
        assert args == ["one"]
        assert arg_text == "one"
        reg.add(["feature"], good_command)

    def register_broken_commands(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("register boom")

    monkeypatch.setattr(
        feature_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["feature.broken", "feature.good"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(feature_registry, "biz", recorder)

    def fake_import_module(name: str):
        if name == "feature.broken":
            return SimpleNamespace(__name__="feature.broken", register_commands=register_broken_commands)
        if name == "feature.good":
            return SimpleNamespace(__name__="feature.good", register_commands=register_good_commands)
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr(feature_registry.importlib, "import_module", fake_import_module)

    routes = feature_registry.build_command_routes(
        chat_id=10,
        user_id=20,
        chat_type="private",
        args=["one"],
        arg_text="one",
        builtin_register=builtin_register,
    )

    assert list(routes) == ["builtin", "feature"]
    assert routes["builtin"] is builtin_command
    assert routes["feature"] is good_command
    assert recorder.calls == [
        (
            "⚠️ TG Bot 命令注册失败：模块 register_commands 执行异常，将跳过该模块命令。建议检查该模块的命令注册逻辑。",
            {"模块名": "feature.broken", "exc_info": True},
        )
    ]


def test_build_callback_routes_skips_register_failures_without_polluting_builtin_routes(monkeypatch) -> None:
    recorder = _WarnRecorder()

    def register_good_callbacks(reg: feature_registry.CallbackRegistry) -> None:
        reg.extend(["feature-route"])

    def register_broken_callbacks(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("register boom")

    monkeypatch.setattr(
        feature_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["feature.broken", "feature.good"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(feature_registry, "biz", recorder)

    def fake_import_module(name: str):
        if name == "feature.broken":
            return SimpleNamespace(__name__="feature.broken", register_callbacks=register_broken_callbacks)
        if name == "feature.good":
            return SimpleNamespace(__name__="feature.good", register_callbacks=register_good_callbacks)
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr(feature_registry.importlib, "import_module", fake_import_module)

    routes = feature_registry.build_callback_routes(builtin_routes=["builtin-route"])

    assert routes == ["builtin-route", "feature-route"]
    assert recorder.calls == [
        (
            "⚠️ TG Bot 回调注册失败：模块 register_callbacks 执行异常，将跳过该模块回调。建议检查该模块的回调注册逻辑。",
            {"模块名": "feature.broken", "exc_info": True},
        )
    ]


def test_build_command_routes_keeps_builtin_order_when_feature_import_fails(monkeypatch) -> None:
    recorder = _WarnRecorder()
    builtin_command = object()
    feature_command = object()

    def builtin_register(reg: feature_registry.CommandRegistry) -> None:
        reg.add(["builtin"], builtin_command)

    def register_good_commands(
        reg: feature_registry.CommandRegistry,
        *,
        chat_id: int,
        user_id: int,
        chat_type: str,
        args: list[str],
        arg_text: str,
    ) -> None:
        reg.add(["feature"], feature_command)

    monkeypatch.setattr(
        feature_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["feature.broken", "feature.good"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(feature_registry, "biz", recorder)

    def fake_import_module(name: str):
        if name == "feature.broken":
            raise ImportError("boom")
        if name == "feature.good":
            return SimpleNamespace(__name__="feature.good", register_commands=register_good_commands)
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr(feature_registry.importlib, "import_module", fake_import_module)

    routes = feature_registry.build_command_routes(
        chat_id=10,
        user_id=20,
        chat_type="private",
        args=["one"],
        arg_text="one",
        builtin_register=builtin_register,
    )

    assert list(routes) == ["builtin", "feature"]
    assert routes["builtin"] is builtin_command
    assert routes["feature"] is feature_command
    assert recorder.calls == [
        (
            "⚠️ TG Bot 功能模块导入失败：无法 import 功能模块，将跳过该模块。建议检查模块路径是否正确以及依赖是否已安装。",
            {"模块名": "feature.broken", "exc_info": True},
        )
    ]
