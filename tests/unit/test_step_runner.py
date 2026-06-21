from __future__ import annotations

from types import SimpleNamespace

from notifier.service.step_registry import StepRegistry
from notifier.service.step_runner import StepRunner, _parse_steps


async def _identity_step(value):
    return value


def test_parse_steps_defaults():
    assert _parse_steps("") == ["extract", "enrich", "render", "covers", "content"]


def test_parse_steps_dedup_and_trim():
    assert _parse_steps(" extract , enrich,extract,  render ") == ["extract", "enrich", "render"]


def test_step_runner_parses_string_false_config_strict(monkeypatch):
    from notifier.service import step_runner

    registry = StepRegistry()
    registry.register("extract")(_identity_step)
    registry.register("content")(_identity_step)
    monkeypatch.setattr(step_runner, "get_settings", lambda: SimpleNamespace(PIPELINE_STRICT=None, CONFIG_STRICT="false"))

    runner = StepRunner(steps=["extract", "unknown", "content"], registry=registry)

    assert runner._strict is False


def test_step_runner_parses_string_false_pipeline_strict(monkeypatch):
    from notifier.service import step_runner

    registry = StepRegistry()
    registry.register("extract")(_identity_step)
    registry.register("content")(_identity_step)
    monkeypatch.setattr(step_runner, "get_settings", lambda: SimpleNamespace(PIPELINE_STRICT="false", CONFIG_STRICT=True))

    runner = StepRunner(steps=["extract", "unknown", "content"], registry=registry)

    assert runner._strict is False
