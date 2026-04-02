"""Bootstrap hook runner.

This module implements a tiny "registrar / hooks" pattern for startup/shutdown.

Goals:
- Split the god-function in bootstrap_lifespan into small, focused hooks.
- Support fail-fast for critical hooks while allowing optional hooks to degrade.
- Keep logging consistent with the business log spec (✅/⚠️/❌/▶️ markers).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional

from fastapi import FastAPI

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter("emby_notifier.bootstrap")


HookFn = Callable[[FastAPI, Any], Awaitable[None]]
WhenFn = Callable[[FastAPI, Any], bool]


@dataclass(frozen=True)
class Hook:
    name: str
    fn: HookFn
    critical: bool = True
    when: Optional[WhenFn] = None
    title: Optional[str] = None


def _ensure_report(app: FastAPI) -> Dict[str, Any]:
    rep = getattr(app.state, "startup_report", None)
    if isinstance(rep, dict):
        return rep
    rep = {"hooks": []}
    try:
        app.state.startup_report = rep
    except Exception as exc:
        logger.warn_once(
            "⚠️ 启动报告状态绑定失败：已忽略（不影响 hook 执行）。建议：检查 FastAPI app.state 是否可写。",
            exc=exc,
        )
    return rep


async def run_hooks(app: FastAPI, bag: Any, hooks: List[Hook], *, phase: str) -> None:
    """Run hooks in order.

    - critical hook failure -> raise
    - optional hook failure -> log warning and continue
    """

    rep = _ensure_report(app)
    items: List[Dict[str, Any]] = list(rep.get("hooks") or [])

    for hk in hooks:
        if hk.when is not None:
            try:
                if not bool(hk.when(app, bag)):
                    items.append({"phase": phase, "name": hk.name, "critical": hk.critical, "status": "skipped"})
                    continue
            except Exception as e:
                # Defensive: if the predicate itself fails, treat as critical
                logger.fail(
                    "❌ 启动失败：Hook 条件判断异常。影响：启动流程中止。建议：检查 when() 逻辑与依赖注入，并修复后重启。",
                    hook=hk.name,
                    exc=e,
                    phase=phase,
                    step="bootstrap",
                )
                raise

        disp = hk.title or hk.name
        logger.run(disp, step="bootstrap", phase=phase, hook=hk.name)
        try:
            await hk.fn(app, bag)
            logger.ok(disp, step="bootstrap", phase=phase, hook=hk.name)
            items.append({"phase": phase, "name": hk.name, "critical": hk.critical, "status": "ok"})
        except Exception as e:
            err = f"{type(e).__name__}: {e}".strip(": ")
            if hk.critical:
                logger.fail(
                    "❌ 启动失败：关键 Hook 执行失败。影响：系统无法完整启动。建议：修复对应 hook 后重启。",
                    hook=hk.name,
                    err=err,
                    exc=e,
                    step="bootstrap",
                    phase=phase,
                )
                items.append({"phase": phase, "name": hk.name, "critical": True, "status": "fail", "error": err})
                rep["hooks"] = items
                rep["ok"] = False
                rep["failed_critical"] = hk.name
                raise

            logger.warn(
                "⚠️ 启动降级：Hook 执行失败已忽略并继续启动。影响：相关功能可能不可用。建议：查看 traceback 并修复后重启。",
                hook=hk.name,
                err=err,
                exc=e,
                step="bootstrap",
                phase=phase,
            )
            items.append({"phase": phase, "name": hk.name, "critical": False, "status": "degraded", "error": err})

    rep["hooks"] = items
    # If there is no critical failure, keep ok=True unless already marked false.
    rep.setdefault("ok", True)
