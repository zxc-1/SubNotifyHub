from __future__ import annotations

from pathlib import Path

import pytest

from crawler import cover_cache, forum_image_mirrors
from crawler.forum_image_mirrors import mirror_candidates, remember_good_host

_PATH = "/tupian/forum/202604/24/abc.jpg?x=1"


@pytest.fixture(autouse=True)
def _fresh_preference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", {})


def test_url_outside_mirror_groups_is_returned_unchanged() -> None:
    url = "https://imgfor80.me/images/a.jpg"
    assert mirror_candidates(url) == [url]


def test_mirror_url_expands_to_same_path_on_every_mirror_original_first() -> None:
    assert mirror_candidates(f"https://tu.ymawv.la{_PATH}") == [
        f"https://tu.ymawv.la{_PATH}",
        f"https://tu.ewrewej.la{_PATH}",
        f"https://tu.ldkms.la{_PATH}",
    ]
    assert mirror_candidates(f"https://tu.ldkms.la{_PATH}") == [
        f"https://tu.ldkms.la{_PATH}",
        f"https://tu.ymawv.la{_PATH}",
        f"https://tu.ewrewej.la{_PATH}",
    ]


def test_remembered_host_is_tried_first_for_every_url_in_the_group() -> None:
    remember_good_host(f"https://tu.ewrewej.la{_PATH}")

    assert mirror_candidates("https://tu.ymawv.la/tupian/other.jpg") == [
        "https://tu.ewrewej.la/tupian/other.jpg",
        "https://tu.ymawv.la/tupian/other.jpg",
        "https://tu.ldkms.la/tupian/other.jpg",
    ]


def test_remembering_a_host_outside_the_groups_changes_nothing() -> None:
    remember_good_host("https://imgfor80.me/images/a.jpg")
    assert mirror_candidates(f"https://tu.ymawv.la{_PATH}")[0] == f"https://tu.ymawv.la{_PATH}"


def test_host_match_is_case_insensitive() -> None:
    assert mirror_candidates(f"https://TU.YMAWV.LA{_PATH}")[1:] == [
        f"https://tu.ewrewej.la{_PATH}",
        f"https://tu.ldkms.la{_PATH}",
    ]


@pytest.mark.parametrize(
    "url",
    [
        f"https://tu.ymawv.la:8443{_PATH}",
        f"https://user@tu.ymawv.la{_PATH}",
        "not a url",
        "",
    ],
)
def test_urls_with_port_userinfo_or_garbage_are_not_rewritten(url: str) -> None:
    assert mirror_candidates(url) == ([url] if url else [])


def _restart(monkeypatch: pytest.MonkeyPatch) -> None:
    """模拟进程重启：内存里的偏好清空，下次用到时从磁盘读。"""
    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", None)


def test_remembered_host_survives_a_restart(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
    _restart(monkeypatch)
    remember_good_host(f"https://tu.ewrewej.la{_PATH}")

    _restart(monkeypatch)

    assert mirror_candidates(f"https://tu.ymawv.la{_PATH}")[0] == f"https://tu.ewrewej.la{_PATH}"


@pytest.mark.parametrize(
    "content",
    ["not json", '["tu.ewrewej.la"]', '{"tu.ymawv.la": "evil.example"}', '{"unknown.example": "tu.ewrewej.la"}', '{"tu.ymawv.la": 3}'],
)
def test_unreadable_or_foreign_saved_preference_is_ignored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, content: str) -> None:
    root = tmp_path / "cover_cache"
    root.mkdir()
    (root / "mirror_hosts.json").write_text(content, encoding="utf-8")
    monkeypatch.setenv("COVER_CACHE_DIR", str(root))
    _restart(monkeypatch)

    assert mirror_candidates(f"https://tu.ymawv.la{_PATH}")[0] == f"https://tu.ymawv.la{_PATH}"


def test_cache_eviction_keeps_the_saved_preference(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = tmp_path / "cover_cache"
    monkeypatch.setenv("COVER_CACHE_DIR", str(root))
    monkeypatch.setenv("COVER_CACHE_MAX_FILES", "1")
    _restart(monkeypatch)
    remember_good_host(f"https://tu.ldkms.la{_PATH}")
    for name in ("a.webp", "b.webp", "c.webp"):
        (root / "covers").mkdir(parents=True, exist_ok=True)
        (root / "covers" / name).write_bytes(b"x")

    cover_cache.ensure_cache_limits()

    assert (root / "mirror_hosts.json").exists()
    assert len(list((root / "covers").iterdir())) == 1
