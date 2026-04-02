from __future__ import annotations

from notifier.service.step_runner import _parse_steps


def test_parse_steps_defaults():
    assert _parse_steps("") == ["extract", "enrich", "render", "covers", "content"]


def test_parse_steps_dedup_and_trim():
    assert _parse_steps(" extract , enrich,extract,  render ") == ["extract", "enrich", "render"]
