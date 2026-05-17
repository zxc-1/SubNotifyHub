from __future__ import annotations

import json
import re
import subprocess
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


def _transpile_esm_for_eval(js: str) -> str:
    js = re.sub(r"^import\s.+?;\n", "", js, flags=re.MULTILINE)
    return js.replace("export ", "")


def _run_node_json(script: str) -> object:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return json.loads(proc.stdout)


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
            # 重构后 (.claude/plans/2026-05-10-admin-hotlist-redesign.md):
            # Topbar + Hero + Tab + 三 main + addSub/editRules/confirm modal +
            # itemsDrawer + dirtyDock + cmdPalette 共 24 个骨架级 runtime hook id。
            # 子节点 (filter-bar chips / sub-card / rule chips 等) 在各模块挂载后才出现。
            {
                "addSubModal",
                "addSubUrl",
                "addSubChatId",
                "addSubUseDefaultRules",
                "editRulesModal",
                "editRulesBody",
                "confirmModal",
                "confirmOk",
                "subsGrid",
                "builtinsGrid",
                "defaultsWorkspace",
                "itemsDrawer",
                "drawerBody",
                "hlDirtyDock",
                "cmdPalette",
                "cmdInput",
                "syncPill",
                "brandContext",
                "kpiTotal",
                "kpiActive",
                "kpiIgnored",
                "kpiNew",
                "heroRange",
                "mysubsFilterBar",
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
    main_js = _read_text(_active_js_path("admin_hotlist/src/main.js"))
    builtins_js = _read_text(_active_js_path("admin_hotlist/src/pages/builtins.js"))
    add_sub_modal_js = _read_text(_active_js_path("admin_hotlist/src/pages/builtins/addSubModal.js"))
    defaults_js = _read_text(_active_js_path("admin_hotlist/src/pages/defaults.js"))

    assert "__HOTLIST_BOOTSTRAP__" in html
    assert "addSubChatId" in html
    assert "state.prefChatId" in main_js
    assert "data.pref_chat_id ?? 0" in main_js
    assert "chat_id: chatId" in builtins_js
    assert "chat_id: chatId" in add_sub_modal_js
    assert "缺少 Chat ID" in builtins_js
    assert "缺少 Chat ID" in add_sub_modal_js
    assert "localStorage" in defaults_js
    assert "state.dirty.current" in defaults_js


@pytest.mark.contract
def test_hotlist_main_pref_chat_id_allows_server_empty_reset() -> None:
    main_js = _transpile_esm_for_eval(_read_text(_active_js_path("admin_hotlist/src/main.js")))

    script = f"""
const mainSrc = {json.dumps(main_js)};

const makeClassList = () => ({{
  add() {{}},
  remove() {{}},
  toggle() {{}},
  contains() {{ return false; }},
}});

const subsGrid = {{ innerHTML: '', classList: makeClassList() }};
const builtinsGrid = {{ innerHTML: '', classList: makeClassList() }};
const defaultsWorkspace = {{ innerHTML: '', classList: makeClassList() }};

const byId = {{
  subsGrid,
  builtinsGrid,
  defaultsWorkspace,
  brandContext: {{ textContent: '', classList: makeClassList() }},
  mysubsEmpty: {{ hidden: true }},
  heroRange: {{ classList: makeClassList(), innerHTML: '' }},
  syncPill: {{ classList: makeClassList() }},
}};

const document = {{
  body: {{ classList: makeClassList() }},
  documentElement: {{ setAttribute() {{}}, getAttribute() {{ return 'dark'; }} }},
  getElementById(id) {{ return byId[id] || null; }},
  querySelector(sel) {{
    if (sel.startsWith('#')) return this.getElementById(sel.slice(1));
    return null;
  }},
  querySelectorAll() {{ return []; }},
  createElement() {{
    return {{
      innerHTML: '',
      textContent: '',
      className: '',
      style: {{}},
      dataset: {{}},
      hidden: false,
      classList: makeClassList(),
      setAttribute() {{}},
      removeAttribute() {{}},
      addEventListener() {{}},
      appendChild() {{}},
      focus() {{}},
      closest() {{ return null; }},
      querySelector() {{ return null; }},
      querySelectorAll() {{ return []; }},
    }};
  }},
  addEventListener() {{}},
  removeEventListener() {{}},
  readyState: 'loading',
}};

const window = {{
  __HOTLIST_BOOTSTRAP__: {{ pref_chat_id: -1001234567890 }},
  adminApi: {{ hotlist: {{}} }},
  addEventListener() {{}},
  removeEventListener() {{}},
  matchMedia() {{
    return {{ matches: false, addEventListener() {{}}, removeEventListener() {{}} }};
  }},
}};

const history = {{ replaceState() {{}}, pushState() {{}} }};
const location = {{ href: 'http://localhost/admin/hotlist', search: '' }};
const localStorage = {{ getItem() {{ return null; }}, setItem() {{}} }};
const URL = globalThis.URL;
const URLSearchParams = globalThis.URLSearchParams;
const CustomEvent = class {{ constructor(type, init = {{}}) {{ this.type = type; this.detail = init.detail; }} }};
const setTimeout = (fn) => (typeof fn === 'function' ? fn() : 0);
const requestAnimationFrame = (fn) => (typeof fn === 'function' ? fn() : 0);
const toast = () => {{}};
const bindGlobalCloseHandlers = () => {{}};
const initDrawer = () => {{}};
const closeDrawer = () => {{}};
const initCmdPalette = () => {{}};
const registerCmd = () => {{}};
const unregisterCmd = () => {{}};
const openCmd = () => {{}};
const initSyncStatus = () => {{}};
const markSynced = () => {{}};
const markLoading = () => {{}};
const markError = () => {{}};
const initHeroStatus = () => {{}};
const updateHero = () => {{}};
const getListTitle = () => '';
const MySubs = {{ init() {{}}, render() {{}} }};
const Builtins = {{ init() {{}}, render() {{}} }};
const Defaults = {{ init() {{}}, render() {{}} }};
    const state = {{
      ready: true,
      tab: 'mysubs',
      range: '24h',
  subs: [],
  builtins: [],
  snapshots: {{}},
  ignoreCounts: {{}},
      defaultRules: {{}},
      prefChatId: -1001234567890,
      dirty: {{ active: false, initialized: false, original: {{}}, current: {{}} }},
}};
const SubsAPI = {{
  async fetchList() {{
    return {{
      ok: true,
      subs: [],
      builtins: [],
      snapshots: {{}},
      ignore_counts: {{}},
      pref_chat_id: '',
      default_rules: {{}},
      detail: '',
    }};
  }},
}};
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const on = () => {{}};
const initTheme = () => {{}};
const getTheme = () => 'dark';
const toggleTheme = () => {{}};
const Icons = {{ sun: '', moon: '' }};

const mod = (() => {{
  {main_js}
  return {{ loadData, state }};
}})();

await mod.loadData();
console.log(JSON.stringify({{ prefChatId: mod.state.prefChatId }}));
"""

    result = _run_node_json(script)
    assert result == {"prefChatId": 0}


@pytest.mark.contract
def test_hotlist_defaults_render_keeps_dirty_current_when_original_rules_are_empty() -> None:
    defaults_js = _transpile_esm_for_eval(_read_text(_active_js_path("admin_hotlist/src/pages/defaults.js")))

    script = f"""
const defaultsSrc = {json.dumps(defaults_js)};

const makeClassList = () => ({{
  add() {{}},
  remove() {{}},
  toggle() {{}},
  contains() {{ return false; }},
}});

const defaultsWorkspace = {{
  innerHTML: '',
  classList: makeClassList(),
}};
const defaultsBody = {{ innerHTML: '', classList: makeClassList() }};
const dfPreview = {{ innerHTML: '', style: {{}}, classList: makeClassList() }};
const dfImpact = {{ textContent: '' }};

const byId = {{
  defaultsWorkspace,
  defaultsBody,
  dfPreview,
  dfImpact,
  hlDirtyDock: {{ classList: makeClassList() }},
  hlDirtyCount: {{ textContent: '' }},
  hlImpact: {{ textContent: '' }},
}};

const document = {{
  querySelector(sel) {{
    if (sel === '#defaultsWorkspace') return defaultsWorkspace;
    if (sel === '#defaultsBody') return defaultsBody;
    if (sel === '#dfPreview') return dfPreview;
    if (sel === '#dfImpact') return dfImpact;
    if (sel === '#hlDirtyDock') return byId.hlDirtyDock;
    if (sel === '#hlDirtyCount') return byId.hlDirtyCount;
    if (sel === '#hlImpact') return byId.hlImpact;
    if (sel === '.defaults-rail') return null;
    return null;
  }},
  querySelectorAll() {{ return []; }},
  createElement() {{
    return {{
      innerHTML: '',
      textContent: '',
      classList: makeClassList(),
      style: {{}},
      addEventListener() {{}},
      appendChild() {{}},
    }};
  }},
}};

    const state = {{
      subs: [],
      defaultRules: {{}},
      dirty: {{
        active: true,
        initialized: true,
        original: {{}},
        current: {{ min_rating: 8 }},
      }},
}};
const toast = () => {{}};
const Icons = new Proxy({{}}, {{ get: () => '' }});
const initDirtyDock = () => {{}};
const refreshDirtyDock = () => {{}};
const hideDirtyDock = () => {{}};
const normalizeRules = (rules) => {{
  const r = (rules && typeof rules === 'object') ? rules : {{}};
  const out = {{}};
  for (const [k, v] of Object.entries(r)) {{
    if (v == null || v === '' || (Array.isArray(v) && !v.length)) continue;
    out[k] = v;
  }}
  return out;
}};
const countInheriting = () => 0;
const RULE_FIELD_KEYS = ['min_rating', 'auto_top_n', 'year_min', 'year_max', 'media', 'region', 'kw_white', 'kw_black', 'block_unrated'];
const DefaultsAPI = {{}};
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const on = () => {{}};
const escapeHtml = (value) => String(value ?? '');
const localStorage = {{ getItem() {{ return null; }}, setItem() {{}} }};

const mod = (() => {{
  {defaults_js}
  return {{ render, state }};
}})();

mod.render();
console.log(JSON.stringify(mod.state.dirty.current));
"""

    result = _run_node_json(script)
    assert result == {"min_rating": 8}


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


@pytest.mark.contract
def test_admin_crawler_task_status_frontend_uses_shared_status_fallback_contract() -> None:
    table_js = _read_text(ROOT / "static" / "admin_crawler" / "src" / "pages" / "tasks" / "table.js")
    dashboard_js = _read_text(ROOT / "static" / "admin_crawler" / "src" / "pages" / "tasks" / "dashboard.js")
    hero_status_js = _read_text(ROOT / "static" / "admin_crawler" / "src" / "components" / "heroStatus.js")

    assert "task.healthStatus || task.runStatus" in table_js
    assert "task.healthStatus || task.runStatus" in dashboard_js
    assert "task.healthStatus || task.runStatus" in hero_status_js

    assert "status === 'running'" in dashboard_js
    assert "status === 'failed'" in dashboard_js
    assert "['success', 'ready'].includes(status)" in dashboard_js

    assert "status === 'running'" in hero_status_js
    assert "status === 'failed'" in hero_status_js
    assert "['success', 'ready'].includes(status)" in hero_status_js
    assert "lastOk" not in hero_status_js.split("renderCounts", 1)[1].split("// 渲染节奏轴", 1)[0]


@pytest.mark.contract
def test_admin_crawler_frontend_running_fallback_does_not_count_as_healthy() -> None:
    dashboard_js = _transpile_esm_for_eval(_read_text(ROOT / "static" / "admin_crawler" / "src" / "pages" / "tasks" / "dashboard.js"))
    hero_status_js = _transpile_esm_for_eval(_read_text(ROOT / "static" / "admin_crawler" / "src" / "components" / "heroStatus.js"))

    script = f"""
const dashboardSrc = {json.dumps(dashboard_js)};
const heroSrc = {json.dumps(hero_status_js)};

function createElement() {{
  let _textContent = '';
  return {{
    get textContent() {{ return _textContent; }},
    set textContent(value) {{ _textContent = String(value); }},
    innerHTML: '',
    style: {{}},
    classList: {{
      _set: new Set(),
      add(...names) {{ for (const name of names) this._set.add(name); }},
      remove(...names) {{ for (const name of names) this._set.delete(name); }},
      values() {{ return this._set.values(); }},
    }},
  }};
}}

function runDashboard() {{
  const elements = {{ '#healthSummary': createElement() }};
  const $ = (sel) => elements[sel] ?? null;
  const state = {{
    tasks: [{{ enabled: true, runStatus: 'running', lastOk: true }}],
    dash: {{}},
  }};
  const mod = (() => {{
    {dashboard_js}
    return {{ renderHealthSummary }};
  }})();
  mod.renderHealthSummary();
  return elements['#healthSummary'].innerHTML;
}}

function runHero() {{
  const elements = {{
    '#hsTotal': createElement(),
    '#hsHealthy': createElement(),
    '#hsIdle': createElement(),
    '#hsFailed': createElement(),
    '#taskCount': createElement(),
    '#taskEnabled': createElement(),
    '#taskDisabled': createElement(),
    '#hsTitle': createElement(),
  }};
  const $ = (sel) => elements[sel] ?? null;
  const mod = (() => {{
    {hero_status_js}
    return {{ renderCounts }};
  }})();
  mod.renderCounts([{{ enabled: true, runStatus: 'running', lastOk: true }}]);
  return {{
    healthy: elements['#hsHealthy'].textContent,
    failed: elements['#hsFailed'].textContent,
    idle: elements['#hsIdle'].textContent,
    title: elements['#hsTitle'].textContent,
    classes: [...elements['#hsTitle'].classList.values()],
  }};
}}

console.log(JSON.stringify({{ dashboard: runDashboard(), hero: runHero() }}));
"""

    result = _run_node_json(script)
    assert isinstance(result, dict)
    assert "0/1" in result["dashboard"]
    assert "<b>1</b> 告警" in result["dashboard"]
    assert result["hero"] == {
        "healthy": "0",
        "failed": "0",
        "idle": "0",
        "title": "系统运行中",
        "classes": [],
    }


@pytest.mark.contract
def test_admin_crawler_dashboard_legacy_last_ok_counts_as_healthy() -> None:
    dashboard_js = _transpile_esm_for_eval(_read_text(ROOT / "static" / "admin_crawler" / "src" / "pages" / "tasks" / "dashboard.js"))

    script = f"""
function createElement() {{
  return {{
    innerHTML: '',
    style: {{}},
  }};
}}

const elements = {{ '#healthSummary': createElement() }};
const $ = (sel) => elements[sel] ?? null;
const state = {{
  tasks: [{{ enabled: true, lastOk: true }}],
  dash: {{}},
}};
const mod = (() => {{
  {dashboard_js}
  return {{ renderHealthSummary }};
}})();
mod.renderHealthSummary();
console.log(JSON.stringify({{ dashboard: elements['#healthSummary'].innerHTML }}));
"""

    result = _run_node_json(script)
    assert isinstance(result, dict)
    assert "1/1" in result["dashboard"]
    assert "<b>1</b> 健康" in result["dashboard"]


@pytest.mark.contract
def test_admin_crawler_task_modal_exposes_page_limit_control() -> None:
    html = _read_text(ROOT / "templates" / "pages" / "admin_crawler.html")
    modal_js = _read_text(_active_js_path("admin_crawler/src/pages/tasks/modal.js"))

    assert 'id="taskPageLimit"' in html
    assert "page_limit:" in modal_js
    assert "taskPageLimit" in modal_js
    assert "default_page_limit" in modal_js


@pytest.mark.contract
def test_admin_crawler_task_modal_new_task_uses_runtime_default_source_page_limit() -> None:
    modal_js = _transpile_esm_for_eval(_read_text(_active_js_path("admin_crawler/src/pages/tasks/modal.js")))

    script = f"""
function createInput(value = '') {{
  return {{
    value,
    checked: false,
    disabled: false,
    dataset: {{}},
    style: {{}},
    addEventListener() {{}},
  }};
}}
function createElement() {{
  return {{
    textContent: '',
    innerHTML: '',
    value: '',
    checked: false,
    disabled: false,
    max: '',
    min: '',
    style: {{}},
    addEventListener() {{}},
    querySelector() {{ return null; }},
    querySelectorAll() {{ return []; }},
  }};
}}

const elements = {{
  '#taskModalTitle': createElement(),
  '#taskName': createInput(),
  '#taskSources': createElement(),
  '#taskSections': createElement(),
  '#taskPageLimit': createInput(),
  '#taskPageLimitHint': createElement(),
  '#kwTags': createElement(),
  '#kwInput': createInput(),
  '#btnDeleteTask': createElement(),
}};
const sourceInputs = [];
const $ = (sel) => elements[sel] ?? null;
const $$ = (sel) => {{
  if (sel === '#taskSources input') return sourceInputs;
  if (sel === '#taskSources input:checked') return sourceInputs.filter((input) => input.checked);
  if (sel === 'input[name=\"freq\"]') return [createInput('daily')];
  if (sel === '#taskSections input[data-source]') return [];
  if (sel === '#taskSections input[data-source]:checked') return [];
  return [];
}};
const on = () => {{}};
const escapeHtml = (value) => String(value ?? '');
const state = {{
  editingTaskId: null,
  currentKeywords: [],
  tasks: [],
  meta: {{
    defaults: {{ source: 'x1080x', page_limit: 13 }},
    sources: [
      {{ id: 'sehuatang', label: '色花堂', default_page_limit: 17, max_page_limit: 200, supports_page_limit: true }},
      {{ id: 't66y', label: 'T66Y', default_page_limit: 1, max_page_limit: 1, supports_page_limit: false }},
      {{ id: 'x1080x', label: 'x1080x', default_page_limit: 13, max_page_limit: 200, supports_page_limit: true }},
    ],
    sections_by_source: {{ sehuatang: ['Z区'], t66y: ['B区'], x1080x: ['中文字幕'] }},
  }},
}};
const Tasks = {{}};
const toast = () => {{}};
const openModal = () => {{}};
const closeModal = () => {{}};
const renderCounts = () => {{}};
const SOURCE_MAP = [
  {{ id: 'sehuatang', label: '色花堂' }},
  {{ id: 't66y', label: 't66y' }},
  {{ id: 'x1080x', label: 'x1080x' }},
];

Object.defineProperty(elements['#taskSources'], 'innerHTML', {{
  get() {{ return this._html || ''; }},
  set(value) {{
    this._html = String(value);
    sourceInputs.length = 0;
    for (const match of this._html.matchAll(/value=\"([^\"]+)\"([^>]*)>/g)) {{
      const input = createInput(match[1]);
      input.checked = /checked/.test(match[2]);
      sourceInputs.push(input);
    }}
  }},
}});

const mod = (() => {{
  {modal_js}
  return {{ createTaskModalController }};
}})();
const controller = mod.createTaskModalController({{ renderTable() {{}}, renderHealthSummary() {{}} }});
controller.openTaskModal(null);

console.log(JSON.stringify({{
  checkedSources: sourceInputs.filter((input) => input.checked).map((input) => input.value),
  pageLimit: elements['#taskPageLimit'].value,
  max: elements['#taskPageLimit'].max,
  disabled: elements['#taskPageLimit'].disabled,
  hint: elements['#taskPageLimitHint'].textContent,
}}));
"""

    result = _run_node_json(script)
    assert result == {
        "checkedSources": ["x1080x"],
        "pageLimit": "13",
        "max": "200",
        "disabled": False,
        "hint": "x1080x 默认 13 页，最多 200 页。",
    }


@pytest.mark.contract
def test_admin_crawler_task_modal_sections_render_source_labels() -> None:
    modal_js = _read_text(_active_js_path("admin_crawler/src/pages/tasks/modal.js"))
    assert "sourceLabel(" in modal_js
    assert "SOURCE_MAP" in modal_js


@pytest.mark.contract
def test_admin_crawler_task_status_filters_include_running_and_paused_contract() -> None:
    table_js = _read_text(_active_js_path("admin_crawler/src/pages/tasks/table.js"))
    assert 'data-value="running"' not in table_js
    assert "tableState.filterStatus === 'enabled'" not in table_js
    assert "tableState.filterStatus === 'running'" in table_js
    assert "tableState.filterStatus === 'healthy'" in table_js
