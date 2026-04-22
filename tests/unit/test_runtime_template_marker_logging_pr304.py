from __future__ import annotations

from types import SimpleNamespace

from core.exceptions import runtime_template


class _MarkerRejectedError(Exception):
    def __setattr__(self, name: str, value) -> None:  # type: ignore[override]
        if name == runtime_template._HANDLED_MARKER:
            raise TypeError("marker blocked")
        super().__setattr__(name, value)


def test_mark_handled_exception_logs_when_marker_assignment_fails(monkeypatch) -> None:
    seen: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(
        runtime_template,
        "biz",
        SimpleNamespace(detail=lambda *args, **kwargs: seen.append((args, kwargs))),
        raising=False,
    )

    exc = _MarkerRejectedError("boom")

    assert runtime_template._mark_handled_exception(exc) is exc
    assert seen, "marker 写入失败时应该留一条可追踪日志，别再闷声吞掉"
    assert "handled marker" in str(seen[0][0][0]).lower()
