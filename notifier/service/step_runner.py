from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional

from core.bool_flags import parse_bool_flag
from core.exceptions.base import ValidationError
from core.logging import get_biz_logger
from core.metrics import metrics
from domain.events import SourceEvent
from domain.models import NotificationContent
from settings.runtime import get_settings

from .pipeline import build_content, enrich, extract_meta, render_step, resolve_covers
from .step_registry import StepRegistry, default_registry
from .step_registry import register as register_step

"""Pipeline step runner (P2).

Goal:
  - Make the processing pipeline extensible via configurable step chain.
  - Keep backward compatibility: existing step functions remain as-is.

The runner wraps the existing step functions:
  extract_meta -> enrich -> render_step -> resolve_covers -> build_content
and adds:
  - step registry/mapping
  - per-step latency metrics
"""


StepFn = Callable[[Any], Awaitable[Any]]


@dataclass(frozen=True)
class Step:
    name: str
    fn: StepFn


async def _wrap_step(name: str, fn: StepFn, arg: Any) -> Any:
    t0 = time.perf_counter()
    try:
        return await fn(arg)
    finally:
        dt_ms = (time.perf_counter() - t0) * 1000.0
        metrics.observe(f"pipeline_step_{name}_ms", dt_ms)


@register_step("extract")
async def _step_extract(payload: Dict[str, Any] | SourceEvent) -> Any:
    return await extract_meta(payload)


@register_step("enrich")
async def _step_enrich(ctx: Any) -> Any:
    return await enrich(ctx)


@register_step("render")
async def _step_render(ctx: Any) -> Any:
    return await render_step(ctx)


@register_step("covers")
async def _step_covers(ctx: Any) -> Any:
    return await resolve_covers(ctx)


@register_step("content")
async def _step_content(ctx: Any) -> NotificationContent:
    # build_content is sync; wrap as awaitable.
    # Add a business-log group so the TG push chain is visible end-to-end.
    biz = get_biz_logger(__name__)
    with biz.entry(domain="通知流水线", action="构建通知内容", group_title="构建通知内容"):
        biz.step("整理展示字段并生成最终 NotificationContent", i=1, total=1)
        out = build_content(ctx)
        biz.ok(
            "✅ 构建通知内容成功：已生成 NotificationContent（包含文案与封面候选）。无需操作。",
            有文本=bool(getattr(out, "text", "") or ""),
            有fanart=bool(getattr(out, "fanart_path", None) or getattr(out, "fanart_url", None)),
            有poster=bool(getattr(out, "poster_path", None) or getattr(out, "poster_url", None)),
        )
        return out


def _parse_steps(raw: str) -> list[str]:
    s = str(raw or "").strip()
    if not s:
        return ["extract", "enrich", "render", "covers", "content"]
    out: list[str] = []
    for part in s.split(","):
        k = str(part or "").strip().lower()
        if k:
            out.append(k)
    # de-dup preserving order
    seen = set()
    uniq: list[str] = []
    for k in out:
        if k in seen:
            continue
        seen.add(k)
        uniq.append(k)
    return uniq


def parse_steps(raw: str) -> list[str]:
    """Public helper: parse a comma-separated step list."""
    return _parse_steps(raw)


def parse_steps_by_source(raw: str) -> dict[str, list[str]]:
    """Parse per-source pipeline steps.

    Format (one of):
      - "emby=extract,enrich,render; jellyfin=extract_jf,..."
      - newline separated entries
    Separators: ';' or newline.
    """
    s = str(raw or "").strip()
    if not s:
        return {}
    out: dict[str, list[str]] = {}
    chunks: list[str] = []
    for part in s.replace("\n", ";").split(";"):
        pp = str(part or "").strip()
        if pp:
            chunks.append(pp)
    for ch in chunks:
        if "=" not in ch:
            continue
        k, v = ch.split("=", 1)
        key = str(k or "").strip().lower()
        if not key:
            continue
        out[key] = _parse_steps(v)
    return out


def get_steps_for_source(source: str) -> list[str]:
    """Return step chain for a given source (falls back to PIPELINE_STEPS)."""
    s = get_settings()
    by = parse_steps_by_source(getattr(s, "PIPELINE_STEPS_BY_SOURCE", ""))
    key = str(source or "").strip().lower() or "unknown"
    if key in by:
        return by[key]
    # global default
    return _parse_steps(getattr(s, "PIPELINE_STEPS", ""))


class StepRunner:
    """Run the processing pipeline using a configurable step chain."""

    def __init__(self, steps: Optional[list[str]] = None, *, registry: StepRegistry | None = None) -> None:
        if steps is None:
            s = get_settings()
            steps = _parse_steps(getattr(s, "PIPELINE_STEPS", ""))
        self._steps: list[str] = steps
        self._strict = getattr(get_settings(), "PIPELINE_STRICT", None)
        if self._strict is None:
            self._strict = parse_bool_flag(getattr(get_settings(), "CONFIG_STRICT", True), default=True)
        else:
            self._strict = parse_bool_flag(self._strict, default=True)

        self._registry: StepRegistry = registry or default_registry

        # Pre-validate step chain so typos are caught early.
        self._validate()

    def _validate(self) -> None:
        if not self._steps:
            raise ValidationError("PIPELINE_STEPS is empty")

        # Must include extract and content to preserve core semantics.
        required = {"extract", "content"}
        missing = [r for r in sorted(required) if r not in set(self._steps)]
        if missing:
            raise ValidationError(f"PIPELINE_STEPS missing required step(s): {','.join(missing)}")

        unknown = [n for n in self._steps if self._registry.get(n) is None]
        if unknown and self._strict:
            raise ValidationError(f"PIPELINE_STEPS contains unknown step(s): {','.join(unknown)}. available={','.join(self._registry.list_registered())}")

    async def run(self, payload: Dict[str, Any] | SourceEvent) -> Optional[NotificationContent]:
        cur: Any = payload
        for name in self._steps:
            fn = self._registry.get(name)
            if not fn:
                # Unknown step name: skip but record in non-strict mode
                metrics.inc("pipeline_unknown_step", labels={"step": name})
                if self._strict:
                    raise ValidationError(f"unknown pipeline step '{name}'. available={','.join(self._registry.list_registered())}")
                continue
            cur = await _wrap_step(name, fn, cur)
            if cur is None:
                return None
        # Ensure return type
        return cur if isinstance(cur, NotificationContent) else None


_DEFAULT_RUNNER: Optional[StepRunner] = None


def build_default_runner() -> StepRunner:
    global _DEFAULT_RUNNER
    if _DEFAULT_RUNNER is None:
        _DEFAULT_RUNNER = StepRunner()
    return _DEFAULT_RUNNER


def clear_default_runner() -> None:
    global _DEFAULT_RUNNER
    _DEFAULT_RUNNER = None


def preflight_validate_pipeline() -> None:
    """Validate pipeline config at startup.

    Called by app bootstrap so configuration issues surface before first webhook.
    """
    _ = build_default_runner()
    # Also validate per-source pipelines (P2)
    try:
        by_src = parse_steps_by_source(getattr(get_settings(), "PIPELINE_STEPS_BY_SOURCE", ""))
        for _src, steps in by_src.items():
            StepRunner(steps=steps)
    except Exception:
        # Strictness is handled by Settings.CONFIG_STRICT via upstream bootstrap
        raise
