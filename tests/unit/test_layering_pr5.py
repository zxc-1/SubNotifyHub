from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read(rel_path: str) -> str:
    return (ROOT / rel_path).read_text(encoding="utf-8")


def test_ports_access_reads_tmdb_matcher_from_registry_without_context(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import ports_access
    from application.usecases.share_resolver.port_registry import set_tmdb_matcher

    class _Matcher:
        pass

    matcher = _Matcher()

    monkeypatch.setattr(ports_access, "get_ctx_optional", lambda: None)
    set_tmdb_matcher(matcher)

    assert ports_access.tmdb() is matcher


def test_hdhive_checkin_wrapper_delegates_to_service_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import checkin as checkin_mod

    captured: list[object] = []

    def _fake_runner(*, on_result=None) -> list[dict[str, str]]:
        captured.append(on_result)
        return [{"ok": True, "username": "dala"}]

    monkeypatch.setattr(
        "services.hdhive.checkin_runner.checkin_all_accounts",
        _fake_runner,
        raising=False,
    )

    def _progress(_done, _total) -> None:
        return None

    assert checkin_mod.checkin_all_accounts() == [{"ok": True, "username": "dala"}]
    # 后台签到任务的进度回调要原样转给 service runner
    assert checkin_mod.checkin_all_accounts(on_result=_progress) == [{"ok": True, "username": "dala"}]
    assert captured == [None, _progress]


@pytest.mark.parametrize(
    ("rel_path", "forbidden"),
    [
        ("core/services/hdhive_checkin.py", "from tg_bot.features.hdhive.checkin import"),
        ("application/usecases/share_resolver/ports_access.py", "from integrations.tmdb_matcher_adapter import"),
        ("application/usecases/share_resolver/ports_access.py", "from integrations.share115_gateway import"),
        ("application/usecases/share_resolver/title_alias.py", "from integrations.tmdb_match.aliases import"),
        ("application/usecases/share_resolver/alias_matching.py", "from integrations.tmdb_match.aliases import"),
        ("domain/events.py", "from core.logging import"),
        ("domain/share115/url.py", "from core.logging import"),
        ("domain/tmdb_match/scoring.py", "from core.logging import"),
        ("domain/tmdb_match/norm.py", "from core.logging import"),
        ("domain/tmdb_match/autopick.py", "from core.logging import"),
        ("domain/utils/episode_agg.py", "from core.logging import"),
        ("integrations/tmdb_gateway.py", "from settings."),
        ("integrations/telegram_client.py", "from settings."),
        ("integrations/webhook_outbox_shadow.py", "from settings."),
        ("integrations/cloud115/qrcode.py", "from settings."),
        ("integrations/tmdb_match/client.py", "from settings."),
        ("integrations/tmdb_match/aliases.py", "from settings."),
        ("integrations/tmdb_match/search.py", "from settings."),
    ],
)
def test_pr5_removes_forbidden_cross_layer_imports(rel_path: str, forbidden: str) -> None:
    assert forbidden not in _read(rel_path)


def test_pr5_layering_baseline_can_be_empty() -> None:
    baseline = _read("tools/baselines/check_layering.txt")
    assert baseline.strip() == ""
