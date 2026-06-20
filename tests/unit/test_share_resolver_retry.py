import ast
from pathlib import Path

from application.usecases.share_resolver.retry import TMDBRateLimitError, classify_http_error

ROOT = Path(__file__).resolve().parents[2]
RETRY_PATH = ROOT / "application/usecases/share_resolver/retry.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = RETRY_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_classify_http_429_ignores_malformed_retry_after():
    err = classify_http_error(429, response_text="rate limited", context={"retry_after": "later"})

    assert isinstance(err, TMDBRateLimitError)
    assert err.retry_after is None


def test_with_retry_is_thin_decorator_facade() -> None:
    source = RETRY_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("with_retry")

    assert "def _retryable_exception_types(" in source
    assert "def _retry_delay_for_error(" in source
    assert "def _log_retry_attempt(" in source
    assert "def _notify_retry_callback(" in source
    assert "async def _call_with_retry(" in source
    assert "_retryable_exception_types(" in func_source
    assert "_call_with_retry(" in func_source
    assert "for attempt in range" not in func_source
    assert "asyncio.sleep" not in func_source
    assert line_count <= 28, f"with_retry 现在还有 {line_count} 行，拆分还没到位"
