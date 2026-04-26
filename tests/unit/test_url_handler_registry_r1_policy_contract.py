from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tg_bot.app import url_handler_registry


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

    assert url_handler_registry._get_feature_module_names(settings) == (
        "feature.alpha",
        "feature.gamma",
    )


def test_build_url_handlers_keeps_builtin_order_when_feature_import_fails(monkeypatch) -> None:
    recorder = _WarnRecorder()
    builtin_handler = url_handler_registry.UrlHandler(
        name="builtin",
        match=lambda _url: False,
        handle_one=lambda **_kwargs: None,
    )
    feature_handler = url_handler_registry.UrlHandler(
        name="feature",
        match=lambda _url: True,
        handle_one=lambda **_kwargs: None,
    )

    monkeypatch.setattr(
        url_handler_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["feature.broken", "feature.good"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(url_handler_registry, "biz", recorder)

    def register_good_handlers(reg: url_handler_registry.UrlHandlerRegistry) -> None:
        reg.add(name=feature_handler.name, match=feature_handler.match, handle_one=feature_handler.handle_one)

    def fake_import_module(name: str):
        if name == "feature.broken":
            raise ImportError("boom")
        if name == "feature.good":
            return SimpleNamespace(__name__="feature.good", register_url_handlers=register_good_handlers)
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr(url_handler_registry.importlib, "import_module", fake_import_module)

    handlers = url_handler_registry.build_url_handlers(builtin=[builtin_handler])

    assert handlers == [builtin_handler, feature_handler]
    assert recorder.calls == [
        (
            "⚠️ TG Bot 功能模块导入失败：无法 import 功能模块，将跳过该模块。建议检查模块路径是否正确以及依赖是否已安装。",
            {"模块名": "feature.broken", "exc_info": True},
        )
    ]


def test_build_url_handlers_skips_register_failures_without_polluting_builtin_handlers(monkeypatch) -> None:
    recorder = _WarnRecorder()
    builtin_handler = url_handler_registry.UrlHandler(
        name="builtin",
        match=lambda _url: False,
        handle_one=lambda **_kwargs: None,
    )
    feature_handler = url_handler_registry.UrlHandler(
        name="feature",
        match=lambda _url: True,
        handle_one=lambda **_kwargs: None,
    )

    def register_good_handlers(reg: url_handler_registry.UrlHandlerRegistry) -> None:
        reg.add(name=feature_handler.name, match=feature_handler.match, handle_one=feature_handler.handle_one)

    def register_broken_handlers(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("register boom")

    monkeypatch.setattr(
        url_handler_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["feature.broken", "feature.good"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(url_handler_registry, "biz", recorder)

    def fake_import_module(name: str):
        if name == "feature.broken":
            return SimpleNamespace(__name__="feature.broken", register_url_handlers=register_broken_handlers)
        if name == "feature.good":
            return SimpleNamespace(__name__="feature.good", register_url_handlers=register_good_handlers)
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr(url_handler_registry.importlib, "import_module", fake_import_module)

    handlers = url_handler_registry.build_url_handlers(builtin=[builtin_handler])

    assert handlers == [builtin_handler, feature_handler]
    assert recorder.calls == [
        (
            "⚠️ TG Bot URL 处理器注册失败：模块 register_url_handlers 执行异常，将跳过该模块 URL 处理器。建议检查该模块的 URL 匹配/处理逻辑。",
            {"模块名": "feature.broken", "exc_info": True},
        )
    ]
