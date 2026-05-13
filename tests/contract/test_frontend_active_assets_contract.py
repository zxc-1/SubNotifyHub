from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _active_js_path(alias: str) -> Path:
    return ROOT / "static" / alias


def _admin_config_src_js_paths() -> list[Path]:
    return sorted((ROOT / "static" / "admin_config" / "src").rglob("*.js"))


def _crawler_src_js_paths() -> list[Path]:
    return sorted((ROOT / "static" / "admin_crawler" / "src").rglob("*.js"))


def _dedup_src_js_paths() -> list[Path]:
    return sorted((ROOT / "static" / "admin_dedup" / "src").rglob("*.js"))


def _hotlist_src_js_paths() -> list[Path]:
    return sorted((ROOT / "static" / "admin_hotlist" / "src").rglob("*.js"))


def _dashboard_src_js_paths() -> list[Path]:
    return sorted((ROOT / "static" / "admin_dashboard" / "src").rglob("*.js"))


def _template_js_aliases(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    return set(
        m.group(1)
        for m in __import__("re").finditer(
            r"static_url\(\s*['\"]((?:js|admin_[a-z_]+)/[^'\"]+\.js)['\"]\s*\)",
            text,
        )
    )


@pytest.mark.contract
def test_active_admin_templates_expose_esm_entry_aliases() -> None:
    assert "admin_hotlist/src/main.js" in _template_js_aliases(ROOT / "templates" / "pages" / "admin_hotlist.html")
    assert "admin_dashboard/src/main.js" in _template_js_aliases(ROOT / "templates" / "pages" / "admin_dashboard.html")
    assert "admin_config/src/main.js" in _template_js_aliases(ROOT / "templates" / "pages" / "admin_config.html")
    assert "admin_dedup/src/main.js" in _template_js_aliases(ROOT / "templates" / "pages" / "admin_dedup.html")
    assert "admin_crawler/src/main.js" in _template_js_aliases(ROOT / "templates" / "pages" / "admin_crawler.html")


@pytest.mark.contract
def test_only_active_admin_page_templates_remain() -> None:
    pages_dir = ROOT / "templates" / "pages"
    names = {p.name for p in pages_dir.glob("*.html")}
    # admin_hotlist_legacy.html: 计划 .claude/plans/2026-05-10-admin-hotlist-redesign.md §9
    # 保留作为回滚兜底, 由 admin/routes_hotlist.py 在 ?legacy=1 时渲染。
    assert names == {
        "admin_config.html",
        "admin_crawler.html",
        "admin_dashboard.html",
        "admin_dedup.html",
        "admin_hotlist.html",
        "admin_hotlist_legacy.html",
    }


@pytest.mark.contract
def test_admin_crawler_uses_official_template_and_static_root() -> None:
    html_path = ROOT / "templates" / "pages" / "admin_crawler.html"
    assert html_path.exists(), "NSFW 页面模板应回归正式命名 admin_crawler.html"

    html = html_path.read_text(encoding="utf-8")
    assert "admin_crawler/style.css" in html
    assert "admin_crawler/src/main.js" in html

    assert not (ROOT / "templates" / "pages" / "admin_crawler_v2.html").exists()
    assert (ROOT / "static" / "admin_crawler").exists()
    assert not (ROOT / "static" / "admin_crawler_v2").exists()


@pytest.mark.contract
def test_legacy_frontend_bundles_are_not_published_anymore() -> None:
    published_names = {p.name for p in (ROOT / "static" / "js").glob("*.js")}

    legacy_js_basenames = {
        "dashboard_working.js",
        "dedup_v20260127.js",
        "forward.js",
        "settings.js",
        "tgbot.js",
    }

    assert published_names.isdisjoint(legacy_js_basenames)


@pytest.mark.contract
def test_active_bundle_aliases_exist_as_source_files() -> None:
    template_paths = [
        ROOT / "templates" / "dashboard.html",
        ROOT / "templates" / "pages" / "admin_dashboard.html",
        ROOT / "templates" / "pages" / "admin_config.html",
        ROOT / "templates" / "pages" / "admin_hotlist.html",
        ROOT / "templates" / "pages" / "admin_dedup.html",
        ROOT / "templates" / "pages" / "admin_crawler.html",
    ]
    expected_aliases = set()
    for path in template_paths:
        expected_aliases.update(_template_js_aliases(path))
    missing = sorted(alias for alias in expected_aliases if not (ROOT / "static" / alias).exists())
    assert not missing, f"active frontend source bundles are missing: {missing}"


@pytest.mark.contract
def test_frontend_source_mode_has_no_manifest_or_hashed_bundles() -> None:
    manifest_path = ROOT / "static" / "asset-manifest.json"
    assert not manifest_path.exists(), "源码直出模式下不应再保留 asset-manifest.json"

    hashed_pattern = re.compile(r"\.[0-9a-f]{8,}\.(?:js|css)$")
    offenders: list[str] = []
    for base in [ROOT / "static" / "js", ROOT / "static" / "css"]:
        for path in sorted(base.glob("*.*")):
            if path.is_file() and hashed_pattern.search(path.name):
                offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"源码直出模式下不应再发布 hash 静态产物: {offenders}"


@pytest.mark.contract
def test_active_templates_no_longer_use_inline_onclick() -> None:
    targets = [
        ROOT / "templates" / "dashboard.html",
        ROOT / "templates" / "pages" / "admin_dashboard.html",
        ROOT / "templates" / "pages" / "admin_config.html",
        ROOT / "templates" / "pages" / "admin_hotlist.html",
        ROOT / "templates" / "pages" / "admin_dedup.html",
        ROOT / "templates" / "pages" / "admin_crawler.html",
    ]
    offenders = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        if "onclick=" in text:
            offenders.append(path.name)
    assert not offenders, f"active templates still use inline onclick: {offenders}"


@pytest.mark.contract
def test_legacy_route_files_are_not_shipped_anymore() -> None:
    legacy = [
        ROOT / "admin" / "routes_forward.py",
        ROOT / "admin" / "routes_settings.py",
        ROOT / "admin" / "routes_tg_bot.py",
    ]
    offenders = [p.name for p in legacy if p.exists()]
    assert not offenders, f"legacy route files are still shipped: {offenders}"


@pytest.mark.contract
def test_active_frontend_has_no_action_expr_left() -> None:
    targets = [ROOT / "templates", ROOT / "static" / "js"]
    offenders = []
    for base in targets:
        for path in base.rglob("*"):
            if path.is_file() and path.suffix in {".html", ".js"}:
                text = path.read_text(encoding="utf-8")
                if "data-action-expr" in text:
                    offenders.append(path.name)
    assert not offenders, f"active frontend still uses data-action-expr: {sorted(set(offenders))}"


@pytest.mark.contract
def test_legacy_test_endpoint_aliases_removed() -> None:
    files = [ROOT / "admin" / "routes_config.py", ROOT / "admin" / "routes_cloud115.py", ROOT / "admin" / "routes_mediahelp.py"]
    legacy_markers = ["/admin/settings/test_emby", "/admin/tg-bot/115/test", "/admin/tg-bot/mediahelp/test"]
    offenders = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for marker in legacy_markers:
            if marker in text:
                offenders.append(marker)
    assert not offenders, f"legacy test endpoint aliases still exist: {offenders}"


@pytest.mark.contract
def test_active_frontend_js_uses_registry_dispatch_not_function_path_invocation() -> None:
    common_js = _active_js_path("js/common.js").read_text(encoding="utf-8")
    assert "registerActionHandlers" in common_js
    assert "__snhActionRegistry" in common_js
    assert "invokeDataCall" not in common_js


@pytest.mark.contract
def test_admin_api_entry_exists() -> None:
    assert (ROOT / "static" / "js" / "admin-api.js").exists()


@pytest.mark.contract
def test_active_frontend_data_actions_are_not_function_paths() -> None:
    targets = [
        _active_js_path("js/hotlist.js"),
        _active_js_path("js/hdhive_ui.js"),
        _active_js_path("js/dashboard.js"),
        _active_js_path("js/common.js"),
        *_hotlist_src_js_paths(),
        *_crawler_src_js_paths(),
        *_dedup_src_js_paths(),
    ]
    offenders = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        if 'data-action="CrawlerUI.' in text or 'data-action="HDHiveUI.' in text:
            offenders.append(path.name)
    assert not offenders, f"active frontend still uses function-path actions: {offenders}"


@pytest.mark.contract
def test_admin_api_is_independent_from_common_transport_globals() -> None:
    text = (ROOT / "static" / "js" / "admin-api.js").read_text(encoding="utf-8")
    forbidden = ["requireFn(", "snhGetJson", "snhPostJson", "snhPutJson", "snhDeleteJson"]
    offenders = [marker for marker in forbidden if marker in text]
    assert not offenders, f"admin-api.js still depends on common transport globals: {offenders}"


@pytest.mark.contract
def test_admin_api_file_exists() -> None:
    path = ROOT / "static" / "js" / "admin-api.js"
    assert path.exists(), "admin-api.js must exist"


@pytest.mark.contract
def test_active_frontend_prefers_admin_api_for_pages() -> None:
    targets = [
        _active_js_path("js/hotlist.js"),
        _active_js_path("js/hdhive_ui.js"),
        *_dashboard_src_js_paths(),
        *_hotlist_src_js_paths(),
        *_admin_config_src_js_paths(),
        *_crawler_src_js_paths(),
        *_dedup_src_js_paths(),
    ]
    offenders = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        if "snhGetJson(" in text or "snhPostJson(" in text or "snhFetchJson(" in text:
            offenders.append(path.name)
    assert not offenders, f"active page js should use adminApi/http wrappers: {offenders}"


@pytest.mark.contract
def test_active_frontend_has_no_data_args_left() -> None:
    targets = [ROOT / "templates", ROOT / "static" / "js"]
    offenders = []
    for base in targets:
        for path in base.rglob("*"):
            if path.is_file() and path.suffix in {".html", ".js"}:
                text = path.read_text(encoding="utf-8")
                if "data-args=" in text:
                    offenders.append(path.name)
    assert not offenders, f"active frontend still uses data-args: {sorted(set(offenders))}"


@pytest.mark.contract
def test_cloud115_qrcode_legacy_aliases_removed() -> None:
    text = (ROOT / "admin" / "routes_cloud115.py").read_text(encoding="utf-8")
    forbidden = ["/admin/tg-bot/115/qrcode/start", "/admin/tg-bot/115/qrcode/poll"]
    offenders = [marker for marker in forbidden if marker in text]
    assert not offenders, f"cloud115 qrcode legacy aliases still exist: {offenders}"


@pytest.mark.contract
def test_no_legacy_hdhive_or_cloud115_admin_paths() -> None:
    targets = [
        ROOT / "admin" / "routes_cloud115.py",
        ROOT / "admin" / "routes_hdhive.py",
        ROOT / "static" / "js" / "admin-api.js",
    ]
    forbidden = [
        "/admin/tg-bot/115/downpath",
        "/admin/hdhive/checkin/run",
    ]
    offenders = {}
    for path in targets:
        text = path.read_text(encoding="utf-8")
        hits = [needle for needle in forbidden if needle in text]
        if hits:
            offenders[path.name] = hits
    assert not offenders, f"legacy hdhive/cloud115 admin paths remain: {offenders}"
