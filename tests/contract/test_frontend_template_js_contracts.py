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
            # ESM 重构后 (.claude/plans/admin-dedup-redesign.md P2/P3/P4):
            # 三 Tab 容器 + 命令面板 + Hero KPI 共 7 个 runtime hook id, 业务级
            # 子节点 (filterBar/groupGridRoot/heroCta 等) 在各模块挂载后才出现,
            # 这里只断言模板天然就在的骨架 id。
            {
                "page-duplicates",
                "page-monitor",
                "page-settings",
                "cmdPalette",
                "cmdInput",
                "cmdList",
                "kpiGroups",
                "kpiSize",
                "syncPill",
                "brandContext",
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


# NOTE: 老 static/js/dedup.js 已在 admin_dedup ESM 重构后退场（见
# `.claude/plans/admin-dedup-redesign.md` P5 阶段）。原 `mustEl()` DOM 契约
# 现由 `tests/unit/test_admin_dedup_page.py` 在新模板 + ESM 模块层重新验证。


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
    admin_config_spa_dir = ROOT / "static" / "admin_config" / "src" / "pages"
    expected_in_forward = {
        "forward_mediahelp_username",
        "forward_mediahelp_password",
    }
    expected_in_hdhive = {
        "hdhive_checkin_schedule_mode",
        "hdhiveRandomWindowGroup",
        "hdhiveCronGroup",
        "hdhive_checkin_cron",
    }
    if admin_config_spa_dir.exists():
        # 新 SPA 形态：这些 DOM ID 由 page 模块在客户端动态渲染，因此检查 panel 源码。
        forward_js = _read_text(admin_config_spa_dir / "forward.js")
        hdhive_js = _read_text(admin_config_spa_dir / "hdhive.js")
        missing_forward = sorted(eid for eid in expected_in_forward if eid not in forward_js)
        missing_hdhive = sorted(eid for eid in expected_in_hdhive if eid not in hdhive_js)
        assert not missing_forward, f"forward.js panel missing runtime hook ids: {missing_forward}"
        assert not missing_hdhive, f"hdhive.js panel missing runtime hook ids: {missing_hdhive}"
        return

    # 旧 monolithic 形态：ID 直接保留在模板 / config.js / hdhive_ui.js 中。
    html = _read_text(ROOT / "templates" / "pages" / "admin_config.html")
    config_js = _read_text(ROOT / "static" / "js" / "config.js")
    hdhive_js = _read_text(ROOT / "static" / "js" / "hdhive_ui.js")

    missing_forward = sorted(eid for eid in expected_in_forward if eid not in html and eid not in config_js)
    missing_hdhive = sorted(eid for eid in expected_in_hdhive if eid not in html and eid not in config_js and eid not in hdhive_js)
    assert not missing_forward, f"legacy admin_config missing forward runtime hook ids: {missing_forward}"
    assert not missing_hdhive, f"legacy admin_config missing hdhive runtime hook ids: {missing_hdhive}"


@pytest.mark.contract
def test_admin_config_telegram_probe_skips_empty_token_without_network_call() -> None:
    telegram_js = _read_text(ROOT / "static" / "admin_config" / "src" / "pages" / "telegram.js")

    assert "请先填写 Telegram Bot Token" in telegram_js
    assert "未配置 TG_BOT_TOKEN" in telegram_js
    assert "if (!formToken)" in telegram_js

    empty_guard_idx = telegram_js.index("if (!formToken)")
    network_call_idx = telegram_js.index("await testTelegram")
    assert empty_guard_idx < network_call_idx


@pytest.mark.contract
def test_admin_config_telegram_probe_skips_empty_token_without_network_call() -> None:
    telegram_js = _read_text(ROOT / "static" / "admin_config" / "src" / "pages" / "telegram.js")

    assert "请先填写 Telegram Bot Token" in telegram_js
    assert "未配置 TG_BOT_TOKEN" in telegram_js
    assert "if (!formToken)" in telegram_js

    empty_guard_idx = telegram_js.index("if (!formToken)")
    network_call_idx = telegram_js.index("await testTelegram")
    assert empty_guard_idx < network_call_idx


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
    # admin_config 已迁移到 SPA（static/admin_config/src/）；旧 static/js/config.js 已移除。
    # 把 forbidden 检查转到新模块的全部 *.js 上，确保侧栏遗物没有被复活。
    common_js = _read_text(_active_js_path("js/common.js"))

    admin_config_src_dir = ROOT / "static" / "admin_config" / "src"
    admin_config_texts: list[tuple[str, str]] = [(str(p.relative_to(ROOT)), _read_text(p)) for p in sorted(admin_config_src_dir.rglob("*.js"))]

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

    config_offenders: list[str] = []
    for rel, text in admin_config_texts:
        for marker in config_forbidden:
            if marker in text:
                config_offenders.append(f"{rel}::{marker}")
    common_offenders = [marker for marker in common_forbidden if marker in common_js]
    assert not config_offenders, f"admin_config 模块仍保留已删除侧栏逻辑: {config_offenders}"
    assert not common_offenders, f"common.js 仍保留已删除侧栏动作分发: {common_offenders}"


@pytest.mark.contract
def test_legacy_admin_config_assets_removed() -> None:
    admin_config_spa_dir = ROOT / "static" / "admin_config" / "src"

    if not admin_config_spa_dir.exists():
        # 旧 monolithic 形态仍是当前主干的正式面，不能把现役资源误判成遗留。
        legacy_html = _read_text(ROOT / "templates" / "pages" / "admin_config.html")
        assert "static_url('js/config.js')" in legacy_html
        assert "static_url('css/admin-config.css')" in legacy_html
        assert "static_url('css/config.css')" in legacy_html
        return

    # admin_config 完成 SPA 迁移后，旧 monolithic 资源不应继续留在仓库。
    legacy = [
        ROOT / "static" / "js" / "config.js",
        ROOT / "static" / "css" / "admin-config.css",
        ROOT / "static" / "css" / "config.css",
    ]
    leftover = [str(p.relative_to(ROOT)) for p in legacy if p.exists()]
    assert not leftover, f"legacy admin_config assets must be removed: {leftover}"


@pytest.mark.contract
def test_legacy_crawler_frontend_resources_are_removed() -> None:
    legacy_paths = [
        _active_js_path("js/crawler.js"),
        ROOT / "static" / "css" / "crawler.css",
        ROOT / "templates" / "pages" / "admin_crawler_v2.html",
    ]

    assert not [p for p in legacy_paths if p.exists()]

    html = _read_text(ROOT / "templates" / "pages" / "admin_crawler.html")
    assert "admin_crawler/style.css" in html
    assert "admin_crawler/src/main.js" in html


@pytest.mark.contract
def test_admin_crawler_task_run_merges_returned_task_state() -> None:
    module_text = "\n".join(
        _read_text(path)
        for path in [
            _active_js_path("admin_crawler/src/pages/tasks.js"),
            _active_js_path("admin_crawler/src/pages/tasks/table.js"),
        ]
        if path.exists()
    )

    assert "res.task" in module_text
    assert "Object.assign(" in module_text


@pytest.mark.contract
def test_admin_crawler_frontend_no_longer_uses_mock_runtime_or_mock_result_shape() -> None:
    tasks_module_text = "\n".join(
        _read_text(path)
        for path in [
            _active_js_path("admin_crawler/src/pages/tasks.js"),
            _active_js_path("admin_crawler/src/pages/tasks/dashboard.js"),
            _active_js_path("admin_crawler/src/pages/tasks/table.js"),
            _active_js_path("admin_crawler/src/pages/tasks/modal.js"),
        ]
        if path.exists()
    )
    wall_js = _read_text(_active_js_path("admin_crawler/src/pages/wall.js"))

    assert "import('../../mock/taskDash.js')" not in tasks_module_text
    assert "res.ok" not in wall_js


@pytest.mark.contract
def test_admin_crawler_settings_modal_no_longer_keeps_fake_default_values() -> None:
    html = _read_text(ROOT / "templates" / "pages" / "admin_crawler.html")

    forbidden_markers = [
        'value="/Movies/NSFW"',
        'value="UID=xxxxxxxxxx; CID=xxxxxxxxxx"',
        'value="http://192.168.1.10:19798"',
    ]
    offenders = [marker for marker in forbidden_markers if marker in html]
    assert not offenders, f"settings modal still keeps fake hardcoded values: {offenders}"


@pytest.mark.contract
def test_admin_crawler_task_modal_restores_real_keywords_input() -> None:
    html = _read_text(ROOT / "templates" / "pages" / "admin_crawler.html")
    modal_module_text = "\n".join(
        _read_text(path)
        for path in [
            _active_js_path("admin_crawler/src/pages/tasks.js"),
            _active_js_path("admin_crawler/src/pages/tasks/modal.js"),
        ]
        if path.exists()
    )

    assert 'id="kwTags"' in html
    assert 'id="kwInput"' in html
    assert "state.currentKeywords" in modal_module_text
    assert "keywords: state.currentKeywords.slice()" in modal_module_text


@pytest.mark.contract
def test_admin_crawler_frontend_contains_no_v2_names() -> None:
    targets = [
        ROOT / "admin" / "routes.py",
        ROOT / "admin" / "routes_crawler.py",
        ROOT / "admin" / "routes_crawler_api.py",
        ROOT / "templates" / "pages" / "admin_crawler.html",
        *(ROOT / "static" / "admin_crawler").rglob("*"),
    ]
    offenders: dict[str, list[str]] = {}
    forbidden = [
        "admin_crawler_v2",
        "routes_crawler_v2_api",
        "/admin/crawler/v2/api",
        "/admin/crawler/v2",
    ]
    for path in targets:
        if not path.exists() or not path.is_file():
            continue
        text = _read_text(path)
        hits = [needle for needle in forbidden if needle in text]
        if hits:
            offenders[str(path.relative_to(ROOT))] = hits
    assert not offenders, offenders


@pytest.mark.contract
def test_admin_crawler_tasks_page_is_split_into_focused_modules() -> None:
    tasks_entry = _read_text(_active_js_path("admin_crawler/src/pages/tasks.js"))
    expected_modules = {
        "admin_crawler/src/pages/tasks/dashboard.js": "./tasks/dashboard.js",
        "admin_crawler/src/pages/tasks/table.js": "./tasks/table.js",
        "admin_crawler/src/pages/tasks/modal.js": "./tasks/modal.js",
    }

    missing_files = [rel_path for rel_path in expected_modules if not (ROOT / "static" / rel_path).exists()]
    assert not missing_files, f"tasks page split modules missing: {missing_files}"

    missing_imports = [import_path for import_path in expected_modules.values() if import_path not in tasks_entry]
    assert not missing_imports, f"tasks.js must import focused task modules: {missing_imports}"


@pytest.mark.contract
def test_admin_crawler_tasks_styles_are_split_by_page_section() -> None:
    tasks_css = _read_text(_active_js_path("admin_crawler/src/styles/tasks.css"))
    expected_imports = [
        "./tasks-hero.css",
        "./tasks-insights.css",
        "./tasks-table.css",
    ]

    missing_files = [
        rel_path
        for rel_path in (
            "admin_crawler/src/styles/tasks-hero.css",
            "admin_crawler/src/styles/tasks-insights.css",
            "admin_crawler/src/styles/tasks-table.css",
        )
        if not (ROOT / "static" / rel_path).exists()
    ]
    assert not missing_files, f"tasks style split files missing: {missing_files}"

    missing_imports = [import_path for import_path in expected_imports if import_path not in tasks_css]
    assert not missing_imports, f"tasks.css must import split style files: {missing_imports}"
