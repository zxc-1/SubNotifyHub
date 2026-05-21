from __future__ import annotations

import textwrap
from types import SimpleNamespace

import pytest

from web_access.constants import HTTP_MODE, PAGE_STATE_CHALLENGE, PAGE_STATE_SUCCESS, STEALTH_MODE
from web_access.models import PageRequest, PageSnapshot


def _snapshot(
    *,
    ok: bool,
    mode: str,
    page_state: str,
    status: int,
    timing_ms: float,
    backend: str | None = None,
) -> PageSnapshot:
    metadata: dict[str, object] = {"timing_total_ms": timing_ms}
    if backend is not None:
        metadata["stealth_backend"] = backend
    if page_state == PAGE_STATE_CHALLENGE:
        metadata["challenge_seen_in_chain"] = True
    return PageSnapshot(
        ok=ok,
        url="https://agaghhh.cc/forum.php?mod=viewthread&tid=123",
        final_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=123",
        mode=mode,
        status=status,
        html="<html><body>ok</body></html>" if ok else "<html><body>challenge</body></html>",
        text="ok" if ok else "challenge",
        title="OK" if ok else "Challenge",
        metadata=metadata,
        errors=[],
        page_state=page_state,
    )


def test_smoke_report_includes_gateway_metadata() -> None:
    from scripts import smoke_test as smoke_script

    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        purpose="list",
        session_key="x1080x:list",
        wait_selector="#threadlist",
    )
    snapshot = _snapshot(
        ok=True,
        mode=STEALTH_MODE,
        page_state=PAGE_STATE_SUCCESS,
        status=200,
        timing_ms=987.6,
        backend="cloakbrowser",
    )
    snapshot.metadata["challenge_seen_in_chain"] = True
    snapshot.metadata["fallback_reason"] = "challenge"
    snapshot.metadata["attempt_index"] = 2
    snapshot.metadata["challenge_kind"] = "cf_js"
    snapshot.metadata["page_transport_chain"] = ["http", "http_replay", "stealth"]
    snapshot.metadata["http_retry_count"] = 1

    report = smoke_script.build_smoke_report(request=request, snapshot=snapshot, elapsed_ms=1001.2)

    assert report["request"]["source"] == "x1080x"
    assert report["result"]["ok"] is True
    assert report["result"]["mode"] == STEALTH_MODE
    assert report["result"]["stealth_backend"] == "cloakbrowser"
    assert report["result"]["challenge_seen_in_chain"] is True
    assert report["result"]["timing_total_ms"] == 987.6
    assert report["result"]["fallback_reason"] == "challenge"
    assert report["result"]["attempt_index"] == 2
    assert report["result"]["challenge_kind"] == "cf_js"
    assert report["result"]["page_transport_chain"] == ["http", "http_replay", "stealth"]
    assert report["result"]["http_retry_count"] == 1


def test_snapshot_result_dict_includes_solver_and_transport_fields() -> None:
    from scripts.web_access_tools import snapshot_result_dict

    snapshot = PageSnapshot(
        ok=True,
        url="https://example.com",
        final_url="https://example.com",
        mode=HTTP_MODE,
        status=200,
        html="<html></html>",
        text="ok",
        title="OK",
        metadata={
            "solver_name": "cloudflare_js",
            "solver_ok": True,
            "solver_stage": "replay",
            "solver_failure_reason": "",
            "solver_replay_count": 1,
            "solver_trace": [{"stage": "detect", "ok": True}, {"stage": "replay", "ok": True}],
            "challenge_kind": "cf_js",
            "page_transport_chain": ["http", "http_replay"],
            "http_retry_count": 1,
        },
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )

    result = snapshot_result_dict(snapshot)

    assert result["solver_name"] == "cloudflare_js"
    assert result["solver_ok"] is True
    assert result["solver_stage"] == "replay"
    assert result["solver_failure_reason"] == ""
    assert result["solver_replay_count"] == 1
    assert result["solver_trace"] == [{"stage": "detect", "ok": True}, {"stage": "replay", "ok": True}]
    assert result["challenge_kind"] == "cf_js"
    assert result["page_transport_chain"] == ["http", "http_replay"]
    assert result["http_retry_count"] == 1


def test_snapshot_result_dict_makes_solver_trace_json_safe() -> None:
    from scripts.web_access_tools import snapshot_result_dict

    class _Opaque:
        pass

    snapshot = PageSnapshot(
        ok=True,
        url="https://example.com",
        final_url="https://example.com",
        mode=HTTP_MODE,
        status=200,
        html="<html></html>",
        text="ok",
        title="OK",
        metadata={
            "solver_trace": [{"stage": "detect", "payload": _Opaque()}, _Opaque()],
            "page_transport_chain": ("http", "http_replay"),
        },
        errors=[],
        page_state=PAGE_STATE_SUCCESS,
    )

    result = snapshot_result_dict(snapshot)

    assert isinstance(result["solver_trace"], list)
    assert isinstance(result["solver_trace"][0]["payload"], str)
    assert isinstance(result["solver_trace"][1], str)
    assert result["page_transport_chain"] == ["http", "http_replay"]


@pytest.mark.asyncio
async def test_regression_matrix_report_includes_solver_and_transport_fields(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import regression_matrix as regression_script

    matrix_path = tmp_path / "matrix.yaml"
    matrix_path.write_text(
        textwrap.dedent(
            """
            defaults:
              source: x1080x
              purpose: detail
              session_key: x1080x:agaghhh.cc
            cases:
              - name: x1080x-archiver
                url: https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=123
            """
        ),
        encoding="utf-8",
    )

    snapshot = _snapshot(
        ok=True,
        mode=HTTP_MODE,
        page_state=PAGE_STATE_SUCCESS,
        status=200,
        timing_ms=123.4,
    )
    snapshot.metadata.update(
        {
            "solver_name": "cloudflare_js",
            "solver_ok": True,
            "solver_stage": "replay",
            "solver_failure_reason": "",
            "solver_replay_count": 1,
            "challenge_kind": "cf_js",
            "page_transport_chain": ["http", "http_replay"],
            "http_retry_count": 1,
        }
    )

    class _FakeService:
        async def open(self, request):  # type: ignore[no-untyped-def]
            return snapshot

        def report(self) -> dict[str, object]:
            return {"sessions": [], "metrics": {"totals": {"total": 1, "success": 1, "success_rate": 1.0}}}

        async def close(self) -> None:
            return None

    monkeypatch.setattr(regression_script, "create_page_service", lambda overrides: _FakeService())
    monkeypatch.setattr(regression_script, "runtime_overrides_from_args", lambda args: {})

    report = await regression_script.run_matrix(SimpleNamespace(matrix_path=str(matrix_path), stop_on_fail=False))

    result = report["cases"][0]["result"]
    assert result["solver_name"] == "cloudflare_js"
    assert result["solver_ok"] is True
    assert result["solver_stage"] == "replay"
    assert result["solver_replay_count"] == 1
    assert result["challenge_kind"] == "cf_js"
    assert result["page_transport_chain"] == ["http", "http_replay"]
    assert result["http_retry_count"] == 1


def test_benchmark_summary_aggregates_percentiles_and_distributions() -> None:
    from scripts import benchmark as benchmark_script

    results = [
        benchmark_script.BenchmarkRun(
            index=1, request_url="https://agaghhh.cc/1", snapshot=_snapshot(ok=True, mode=HTTP_MODE, page_state=PAGE_STATE_SUCCESS, status=200, timing_ms=100.0)
        ),
        benchmark_script.BenchmarkRun(
            index=2,
            request_url="https://agaghhh.cc/1",
            snapshot=_snapshot(ok=False, mode=HTTP_MODE, page_state=PAGE_STATE_CHALLENGE, status=403, timing_ms=300.0),
        ),
        benchmark_script.BenchmarkRun(
            index=3,
            request_url="https://agaghhh.cc/1",
            snapshot=_snapshot(ok=True, mode=STEALTH_MODE, page_state=PAGE_STATE_SUCCESS, status=200, timing_ms=200.0, backend="cloakbrowser"),
        ),
    ]

    summary = benchmark_script.summarize_benchmark_runs(results)

    assert summary["totals"]["total"] == 3
    assert summary["totals"]["success_rate"] == 0.6667
    assert summary["totals"]["latency_p50_ms"] == 200.0
    assert summary["totals"]["latency_p95_ms"] == 300.0
    assert summary["mode_distribution"] == {HTTP_MODE: 2, STEALTH_MODE: 1}
    assert summary["page_state_distribution"] == {PAGE_STATE_SUCCESS: 2, PAGE_STATE_CHALLENGE: 1}
    assert summary["stealth_backend_distribution"] == {"cloakbrowser": 1}


def test_regression_matrix_loads_defaults_and_merges_cases(tmp_path) -> None:
    from scripts import regression_matrix as regression_script

    matrix_path = tmp_path / "matrix.yaml"
    matrix_path.write_text(
        textwrap.dedent(
            """
            defaults:
              source: x1080x
              purpose: list
              wait_selector: "#threadlist"
              session_key: x1080x:list
            cases:
              - name: forum-list
                url: https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1
              - name: forum-detail
                purpose: detail
                session_key: x1080x:detail
                url: https://agaghhh.cc/forum.php?mod=viewthread&tid=123&page=1
            """
        ),
        encoding="utf-8",
    )

    cases = regression_script.load_matrix_cases(matrix_path)

    assert len(cases) == 2
    assert cases[0]["name"] == "forum-list"
    assert cases[0]["source"] == "x1080x"
    assert cases[0]["purpose"] == "list"
    assert cases[0]["wait_selector"] == "#threadlist"
    assert cases[1]["name"] == "forum-detail"
    assert cases[1]["purpose"] == "detail"
    assert cases[1]["session_key"] == "x1080x:detail"


def test_policy_audit_report_lists_profiles_and_domain_rules(tmp_path) -> None:
    from scripts import policy_audit as audit_script

    config_path = tmp_path / "profiles.yaml"
    config_path.write_text(
        textwrap.dedent(
            """
            profiles:
              default:
                primary_mode: http
                allow_stealth_fallback: true
                timeout_ms: 15000
                stealth_backend: undetected_chromedriver
                allowed_stealth_backends: [undetected_chromedriver, cloakbrowser]
                cache_policy: bypass
                cache_scope: request
                owner: crawler
                notes: Default profile.
                circuit_breaker_threshold: 3
                circuit_breaker_cooldown_sec: 120
              x1080x:
                primary_mode: http
                allow_stealth_fallback: true
                timeout_ms: 30000
                stealth_backend: undetected_chromedriver
                allowed_stealth_backends: [undetected_chromedriver, cloakbrowser]
                cache_policy: bypass
                cache_scope: request
                owner: crawler
                notes: Pilot profile.
                circuit_breaker_threshold: 2
                circuit_breaker_cooldown_sec: 180
            domain_rules:
              - rule_id: x1080x_all
                source: x1080x
                host_suffix: agaghhh.cc
                profile: x1080x
            backend_capabilities:
              cloakbrowser:
                persistent_session: 3
            """
        ),
        encoding="utf-8",
    )

    report = audit_script.build_policy_audit_report(config_path=str(config_path))

    assert report["summary"]["profile_count"] == 2
    assert report["summary"]["domain_rule_count"] == 1
    assert report["profiles"][1]["name"] == "x1080x"
    assert report["profiles"][1]["stealth_backend"] == "undetected_chromedriver"
    assert report["profiles"][1]["allowed_stealth_backends"] == ["undetected_chromedriver", "cloakbrowser"]
    assert report["profiles"][1]["circuit_breaker_threshold"] == 2
    assert report["domain_rules"][0]["rule_id"] == "x1080x_all"
    assert report["domain_rules"][0]["owner"] == "crawler"


def test_dump_report_serializes_datetime_payloads(capsys) -> None:
    from datetime import datetime, timezone

    from scripts.web_access_tools import dump_report

    payload = {
        "service": {
            "sessions": [
                {
                    "state": {
                        "_last_attempted_at": datetime(2026, 5, 18, 14, 11, 51, tzinfo=timezone.utc).isoformat(),
                    }
                }
            ]
        }
    }

    dump_report(payload, compact_json=True)

    out = capsys.readouterr().out
    assert "_last_attempted_at" in out
    assert "2026-05-18T14:11:51+00:00" in out


def test_snapshot_result_dict_includes_solver_fields() -> None:
    from scripts.web_access_tools import snapshot_result_dict
    from web_access.models import PageSnapshot

    snapshot = PageSnapshot(
        ok=True,
        url="https://example.com",
        final_url="https://example.com",
        mode="http",
        status=200,
        html="<html></html>",
        text="ok",
        title="OK",
        metadata={
            "solver_name": "cloudflare_js",
            "solver_ok": True,
            "solver_replay_count": 1,
        },
        errors=[],
        page_state="success",
    )

    result = snapshot_result_dict(snapshot)

    assert result["solver_name"] == "cloudflare_js"
    assert result["solver_ok"] is True
    assert result["solver_replay_count"] == 1
