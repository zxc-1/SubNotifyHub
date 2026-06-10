from __future__ import annotations

from typing import cast

from pydantic import ValidationError as PydanticValidationError

from core.logging import get_biz_logger

from .all import Settings
from .runtime_health import (
    get_last_good_settings,
    record_settings_build_failure,
    record_settings_build_success,
)

biz = get_biz_logger(__name__)


def format_settings_error(e: Exception, *, limit: int = 10) -> list[str]:
    """Convert exceptions into human-friendly error strings."""

    if isinstance(e, PydanticValidationError):
        out: list[str] = []
        try:
            validation_error = cast(PydanticValidationError, e)
            for it in (validation_error.errors() or [])[:limit]:
                loc = ".".join(str(x) for x in (it.get("loc") or []) if x not in ("__root__",))
                msg = str(it.get("msg") or "").strip()
                if loc:
                    out.append(f"{loc}: {msg}")
                else:
                    out.append(msg or str(it))
        except Exception:
            out = [str(e)]
        return out or [str(e)]
    return [f"{type(e).__name__}: {e}"]


def construct_rescue_settings(*, overrides: dict[str, object] | None = None) -> Settings:
    """Construct a Settings object filled with defaults, bypassing validation."""

    data: dict[str, object] = {}
    try:
        for name, f in getattr(Settings, "model_fields", {}).items():
            try:
                data[name] = f.get_default(call_default_factory=True)
            except Exception as exc:
                biz.warn_once(
                    "⚠️ 获取 Settings 默认值失败：该字段将跳过并继续构建救援配置。",
                    key=f"runtime:rescue_default:{name}",
                    site="settings.runtime_rescue.construct_rescue_settings",
                    field=name,
                    exc=exc,
                )
    except Exception:
        data = {}

    if overrides:
        data.update(dict(overrides))

    try:
        return Settings.model_construct(**data)
    except Exception as e:
        biz.fail(
            "构建救援 Settings 失败（将返回空 model_construct）。建议：请查看 traceback 定位原因并修复后重试；如是升级引入请考虑回滚。",
            exc=e,
        )
        return Settings.model_construct()  # type: ignore[call-arg]


def build_settings_or_raise() -> Settings:
    """Strict build: may raise (used by admin save for rollback)."""

    # 显式传入运行时 .env 路径，避免依赖 Settings.model_config 在 *import 期* 冻结
    # 的 env_file。冻结路径在启动早期（ENV_PATH 尚未就位、或迁移后重载）会指向旧
    # 文件，导致 reload_settings() 读不到迁移/最新写入的值。
    from core.runtime_env import get_env_path

    s = Settings(_env_file=str(get_env_path()))  # type: ignore[call-arg]
    s.validate_required()
    return s


def build_settings_best_effort() -> Settings:
    """Best-effort build: never raises; returns last-good/rescue on failure."""

    last_good = get_last_good_settings()

    try:
        s = build_settings_or_raise()
        record_settings_build_success(s)
        return s
    except Exception as e:
        errs = format_settings_error(e)
        record_settings_build_failure(errs)

        if last_good is not None:
            biz.warn(
                "⚠️ 配置加载失败：已自动回退到最后一次成功配置（last-known-good），应用不会退出。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "请进入管理后台检查并修复配置项格式（尤其是列表/URL/数字类型）。",
                错误预览=errs[:5],
            )
            return last_good

        biz.warn(
            "⚠️ 配置加载失败：当前没有可用的历史配置，已进入救援模式（仅保证管理页面可用）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "请尽快通过管理后台修复配置并保存。",
            错误预览=errs[:5],
        )
        return construct_rescue_settings(overrides={"APP_ROLE": "api", "CONFIG_STRICT": False})
