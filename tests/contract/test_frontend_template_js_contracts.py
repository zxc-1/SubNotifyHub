from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _active_js_path(alias: str) -> Path:
    return ROOT / "static" / alias


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _extract_ids(html: str) -> set[str]:
    return set(re.findall(r'id=["\']([^"\']+)["\']', html))


def _extract_data_srcs(html: str) -> set[str]:
    return set(re.findall(r'data-src=["\']([^"\']+)["\']', html))


@pytest.mark.contract
def test_dashboard_shell_keeps_iframe_model_and_not_inline_nav_loader() -> None:
    html = _read_text(ROOT / "templates" / "dashboard.html")

    expected_pages = {
        "/admin/hotlist",
        "/admin/config",
        "/admin/dedup",
        "/admin/crawler",
    }
    assert expected_pages.issubset(_extract_data_srcs(html))

    forbidden_inline_markers = [
        "document.createElement('iframe')",
        'document.createElement("iframe")',
        ".nav a[data-page]",
        "ensureSubpageLoaded(",
        "switchPage(",
    ]
    offenders = [marker for marker in forbidden_inline_markers if marker in html]
    assert not offenders, "dashboard.html should remain a shell-only template; move nav/iframe behavior into dashboard.js"


@pytest.mark.contract
@pytest.mark.parametrize(
    ("template_rel", "required_ids"),
    [
        (
            "templates/pages/admin_dedup.html",
            {
                "adultDirs",
                "cleanTargetDir",
                "duplicateGroupsList",
                "pagination",
                "monitorEnabled",
                "monitorStrategy",
                "scoreThreshold",
                "monitorLogsList",
            },
        ),
        (
            "templates/pages/admin_hotlist.html",
            {
                "addSubUrl",
                "addSubPolicy",
                "addSubChatId",
                "subsGrid",
                "builtinsGrid",
                "globalRulesDisplay",
                "globalTopN",
                "addSubUseDefaultRules",
                "addSubModal",
            },
        ),
    ],
)
def test_repaired_active_page_templates_keep_runtime_hook_ids(template_rel: str, required_ids: set[str]) -> None:
    html = _read_text(ROOT / template_rel)
    ids = _extract_ids(html)
    missing = sorted(required_ids - ids)
    assert not missing, f"{template_rel} is missing runtime hook ids: {missing}"


@pytest.mark.contract
def test_dedup_js_keeps_hard_dom_contract_on_critical_nodes() -> None:
    js = _read_text(_active_js_path("js/dedup.js"))
    expected_must_el = {
        "duplicateGroupsList",
        "pagination",
        "monitorEnabled",
        "monitorStrategy",
        "scoreThreshold",
        "monitorLogsList",
        "cleanTargetDir",
    }
    missing = [node_id for node_id in sorted(expected_must_el) if f"mustEl('{node_id}')" not in js and f'mustEl("{node_id}")' not in js]
    assert not missing, f"dedup.js lost hard DOM contract checks for: {missing}"
    assert "score_threshold: scorePoints / 10" in js


@pytest.mark.contract
def test_hotlist_template_and_js_keep_chat_id_bootstrap_contract() -> None:
    html = _read_text(ROOT / "templates" / "pages" / "admin_hotlist.html")
    js = _read_text(_active_js_path("js/hotlist.js"))

    assert "__HOTLIST_BOOTSTRAP__" in html
    assert "addSubChatId" in html
    assert "state.prefChatId" in js
    assert "chat_id: chatId" in js
    assert "缺少 Chat ID" in js
    assert "adminApi.hotlist.fetchDefaultRules" in js
    assert "renderGlobalRules" in js


@pytest.mark.contract
def test_config_template_keeps_forward_and_hdhive_runtime_hooks() -> None:
    html = _read_text(ROOT / "templates" / "pages" / "admin_config.html")
    ids = _extract_ids(html)
    expected = {
        "forward_mediahelp_username",
        "forward_mediahelp_password",
        "hdhive_checkin_schedule_mode",
        "hdhiveRandomWindowGroup",
        "hdhiveCronGroup",
        "hdhive_checkin_cron",
    }
    missing = sorted(expected - ids)
    assert not missing, f"admin_config.html missing runtime hook ids: {missing}"


@pytest.mark.contract
def test_config_template_no_longer_renders_bottom_sidebar_summary_cards() -> None:
    html = _read_text(ROOT / "templates" / "pages" / "admin_config.html")

    forbidden_markers = [
        "<h3>配置状态</h3>",
        "<h3>快捷操作</h3>",
        "<h3>帮助</h3>",
        'class="config-sidebar"',
        'data-action="refresh-status"',
        'data-action="test-all-connections"',
        'data-action="clear-all-cache"',
        'data-action="view-logs"',
        'id="status_emby"',
        'id="status_tg"',
        'id="status_tmdb"',
        'id="status_cloud115"',
        'id="status_forward"',
    ]
    offenders = [marker for marker in forbidden_markers if marker in html]
    assert not offenders, f"admin_config.html 仍然保留了应删除的底部侧边卡标记: {offenders}"


@pytest.mark.contract
def test_config_page_js_and_common_actions_drop_removed_sidebar_helpers() -> None:
    config_js = _read_text(_active_js_path("js/config.js"))
    common_js = _read_text(_active_js_path("js/common.js"))

    config_forbidden = [
        "payload?.status",
        "updateStatus(status)",
        "function updateStatus(status)",
        "function testAllConnections()",
        "function clearAllCache()",
        "function viewLogs()",
        "status_emby",
        "status_tg",
        "status_tmdb",
        "status_cloud115",
        "status_forward",
    ]
    common_forbidden = [
        "case 'refresh-status':",
        "case 'test-all-connections':",
        "case 'clear-all-cache':",
        "case 'view-logs':",
    ]

    config_offenders = [marker for marker in config_forbidden if marker in config_js]
    common_offenders = [marker for marker in common_forbidden if marker in common_js]
    assert not config_offenders, f"config.js 仍保留已删除侧栏逻辑: {config_offenders}"
    assert not common_offenders, f"common.js 仍保留已删除侧栏动作分发: {common_offenders}"


@pytest.mark.contract
def test_legacy_crawler_frontend_resources_are_removed() -> None:
    legacy_paths = [
        _active_js_path("js/crawler.js"),
        ROOT / "static" / "css" / "crawler.css",
        ROOT / "templates" / "pages" / "admin_crawler.html",
    ]

    assert not [p for p in legacy_paths if p.exists()]

    html = _read_text(ROOT / "templates" / "pages" / "admin_crawler_v2.html")
    assert "admin_crawler_v2/style.css" in html
    assert "admin_crawler_v2/src/main.js" in html


@pytest.mark.contract
def test_admin_crawler_v2_task_run_merges_returned_task_state() -> None:
    js = _read_text(_active_js_path("admin_crawler_v2/src/pages/tasks.js"))

    assert "res.task" in js
    assert "Object.assign(t, res.task)" in js
