# -*- coding: utf-8 -*-
"""Admin dedup (媒体管理) page smoke + 资源契约。

P5 引入: 在 `static/admin_dedup/` ESM 重构后, 老 `js/dedup.js` 已删, 原 contract
测试 (`test_dedup_js_keeps_hard_dom_contract_on_critical_nodes`) 退场。
本文件接住核心检查:
  - GET /admin/dedup 200
  - 模板挂载 admin_dedup/style.css + admin_dedup/src/main.js
  - 模板含 3 个 Tab 容器与命令面板
  - 模板已不再引用任何老 dedup css/js
  - admin_dedup/src/main.js 入口模块存在
  - admin_dedup/style.css aggregator 14 个 @import 全部 resolve
  - api/client.js 走 canonical /admin/api/dedup BASE
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup.api.base as dedup_api_base
import services.dedup.api.sources as sources_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app

ROOT = Path(__file__).resolve().parents[2]
ADMIN_DEDUP = ROOT / "static" / "admin_dedup"


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[dedup_api_base.get_admin_user] = _admin_user
    return TestClient(app)


# --------------------------------------------------------------------------- #
# 路由 & 渲染
# --------------------------------------------------------------------------- #


def test_admin_dedup_page_renders_new_template() -> None:
    """`/admin/dedup` 200, 走新模板, 引用新资产路径。"""
    with _make_client() as client:
        response = client.get("/admin/dedup")
        assert response.status_code == 200, response.text[:500]
        text = response.text
        # 新资产
        assert "admin_dedup/style.css" in text
        assert "admin_dedup/src/main.js" in text
        # 模板品牌 + Tab 容器
        assert 'class="brand-text">MEDIA' in text
        assert 'id="page-duplicates"' in text
        assert 'id="page-monitor"' in text
        assert 'id="page-settings"' in text
        # 命令面板 / Hero KPI
        assert 'id="cmdPalette"' in text
        assert 'id="kpiGroups"' in text
        assert 'id="kpiSize"' in text
        # tablist 可达性
        assert 'role="tablist"' in text
        assert 'role="tab"' in text


def test_admin_dedup_template_drops_legacy_assets() -> None:
    """新模板必须不再引用任何老 dedup css/js / 旧 base 套件。"""
    html = (ROOT / "templates" / "pages" / "admin_dedup.html").read_text(encoding="utf-8")
    forbidden = [
        "css/dedup.css",
        "js/dedup.js",
        "css/dashboard.css",
        "css/theme-light.css",
        "css/animations.css",
    ]
    offenders = [m for m in forbidden if m in html]
    assert not offenders, f"模板仍残留老资源引用: {offenders}"


def test_legacy_dedup_assets_are_deleted() -> None:
    """P5 删除目标: 老 css/js 真实物理消失。"""
    assert not (ROOT / "static" / "css" / "dedup.css").exists()
    assert not (ROOT / "static" / "js" / "dedup.js").exists()


# --------------------------------------------------------------------------- #
# admin_dedup 模块结构
# --------------------------------------------------------------------------- #


def test_admin_dedup_entrypoints_exist() -> None:
    """admin_dedup 模块的 4 个关键入口必须可读。"""
    must_have = [
        ADMIN_DEDUP / "style.css",
        ADMIN_DEDUP / "src" / "main.js",
        ADMIN_DEDUP / "src" / "api" / "client.js",
        ADMIN_DEDUP / "src" / "store" / "state.js",
    ]
    missing = [str(p.relative_to(ROOT)) for p in must_have if not p.exists()]
    assert not missing, f"admin_dedup 入口缺失: {missing}"


def test_admin_dedup_style_aggregator_resolves_all_imports() -> None:
    """style.css 中所有 @import 路径必须真实存在。"""
    text = (ADMIN_DEDUP / "style.css").read_text(encoding="utf-8")
    refs = re.findall(r"@import\s+url\(\s*['\"]([^'\"]+)['\"]\s*\)", text)
    assert refs, "style.css 未声明任何 @import"
    missing = [r for r in refs if not (ADMIN_DEDUP / r).exists()]
    assert not missing, f"style.css 引用的样式文件缺失: {missing}"


def test_admin_dedup_css_preserves_hidden_attribute_semantics() -> None:
    """组件 display 样式不能覆盖 hidden, 否则终态按钮会被错误显示。"""
    text = (ADMIN_DEDUP / "src" / "styles" / "base.css").read_text(encoding="utf-8")
    normalized = re.sub(r"\s+", " ", text)
    assert "[hidden] { display: none !important; }" in normalized


def test_admin_dedup_api_client_uses_canonical_base() -> None:
    """api/client.js BASE 必须指向 canonical `/admin/api/dedup`, 不能走 legacy `/api/dedup`。"""
    text = (ADMIN_DEDUP / "src" / "api" / "client.js").read_text(encoding="utf-8")
    assert "/admin/api/dedup" in text, "client.js 未使用 canonical /admin/api/dedup"
    # 不应有任何 hard-coded `/api/dedup` (legacy alias)
    assert "'/api/dedup'" not in text and '"/api/dedup"' not in text, "client.js 不应硬编码 legacy /api/dedup"


def test_admin_dedup_template_has_no_legacy_inline_svg_explosion() -> None:
    """新模板内联 SVG 应仅保留 topbar/Hero/Tab/⌘K 的 pre-paint icons (≤ 12)。
    其余图标应改走 components/icons.js, 历史 ~30+ inline SVG 必须减半以上。"""
    html = (ROOT / "templates" / "pages" / "admin_dedup.html").read_text(encoding="utf-8")
    inline_svgs = html.count("<svg")
    assert inline_svgs <= 12, f"模板内联 SVG 数量 {inline_svgs} 过多, 应集中到 components/icons.js"


def test_admin_dedup_refresh_actions_follow_active_tab() -> None:
    """顶栏同步按钮与“刷新当前列表”命令都必须刷新当前激活子页。"""
    text = (ADMIN_DEDUP / "src" / "main.js").read_text(encoding="utf-8")
    assert "function refreshActiveTab()" in text
    assert "if (state.tab === 'monitor') return Monitor.refresh();" in text
    assert "if (state.tab === 'settings') return Settings.refresh();" in text
    assert "return Duplicates.refresh();" in text
    assert "initSyncStatus({ onClick: refreshActiveTab })" in text
    assert "label: '刷新当前列表'" in text and "run: () => refreshActiveTab()" in text


def test_admin_dedup_cmd_palette_keeps_open_state_in_sync_with_modal_close() -> None:
    """命令面板被 Esc / 遮罩关闭后, toggle 私有状态必须同步为关闭。"""
    text = (ADMIN_DEDUP / "src" / "components" / "cmdPalette.js").read_text(encoding="utf-8")
    assert "setModalCloseHandler(overlay, () => { _isOpen = false; });" in text


def test_admin_dedup_modal_escape_does_not_also_close_drawer() -> None:
    """抽屉内确认弹窗按 Esc 只能关弹窗, 不能继续冒泡触发抽屉关闭。"""
    modal = (ADMIN_DEDUP / "src" / "components" / "modal.js").read_text(encoding="utf-8")
    drawer = (ADMIN_DEDUP / "src" / "components" / "drawer.js").read_text(encoding="utf-8")

    assert "e.stopImmediatePropagation();" in modal
    assert "document.querySelector('.dedup-drawer.open')" in modal
    assert "document.querySelector('.modal-overlay.open')" in drawer


def test_admin_dedup_tree_picker_distinguishes_cancel_from_clear() -> None:
    """目录选择器关闭/取消必须结束当前流程，不能与“不限定范围”混为一谈。"""
    tree_picker = (ADMIN_DEDUP / "src" / "components" / "treePicker.js").read_text(encoding="utf-8")
    duplicates = (ADMIN_DEDUP / "src" / "pages" / "duplicates.js").read_text(encoding="utf-8")
    assert "function cancelPicker()" in tree_picker
    assert "finishPick({ cancelled: true });" in tree_picker
    assert "export function isPickerCancelled(result)" in tree_picker
    assert "if (isPickerCancelled(pick)) return;" in duplicates


def test_admin_dedup_tree_picker_hides_invalid_emby_current_button() -> None:
    """Emby 媒体库选择器不应暴露无效的“选择当前目录”按钮。"""
    tree_picker = (ADMIN_DEDUP / "src" / "components" / "treePicker.js").read_text(encoding="utf-8")
    assert "currentBtn.hidden = isEmby" in tree_picker
    assert "currentBtn.disabled = isEmby" in tree_picker
    assert "clearBtn.textContent = isEmby ? '不限定媒体库' : '清除选择';" in tree_picker


def test_admin_dedup_quick_clean_uses_trash_without_missing_move_target() -> None:
    """抽屉快捷清理没有目标目录选择器, 不能发缺 target_dir 的 move 请求。

    Batch 5 / H1c 起, 三处清理调用必须显式带上 ``task_id: state.scan.jobId`` 用于
    后端 hydrate cache + 白名单保护 (CleanRequest.task_id 贯通);
    缺 task_id 的旧调用形式视作回退, 必须红线。
    """
    text = (ADMIN_DEDUP / "src" / "pages" / "duplicates" / "groupDrawer.js").read_text(encoding="utf-8")
    assert "await Files.cleanFile(fileId, { action: 'trash', task_id: state.scan.jobId });" in text
    assert "Clean.executeClean({ file_ids: ids, action: 'trash', task_id: state.scan.jobId })" in text
    assert "Clean.executeClean({ file_ids: targets, action: 'trash', task_id: state.scan.jobId })" in text
    assert "默认移动到待清理目录" not in text


def test_admin_dedup_single_file_whitelist_uses_query_task_context() -> None:
    """单文件加白必须把当前扫描 task_id 放到 query params, 不再塞进 body。"""
    files_api = (ADMIN_DEDUP / "src" / "api" / "files.js").read_text(encoding="utf-8")
    group_drawer = (ADMIN_DEDUP / "src" / "pages" / "duplicates" / "groupDrawer.js").read_text(encoding="utf-8")

    assert "export function whitelistFile(fileId, taskId)" in files_api
    assert "return post(`/files/${encodeURIComponent(fileId)}/whitelist`, { task_id: taskId });" in files_api
    assert "whitelistFile(fileId, body = {})" not in files_api
    assert "await Files.whitelistFile(fileId, state.scan.jobId);" in group_drawer
    assert "Files.whitelistFile(fileId, { task_id:" not in group_drawer


def test_admin_dedup_pending_actions_send_default_json_bodies() -> None:
    """待确认队列单条操作必须带默认 JSON body, 避免后端空体 JSON 解析失败。"""
    text = (ADMIN_DEDUP / "src" / "api" / "pending.js").read_text(encoding="utf-8")
    assert "post(`/pending/${encodeURIComponent(itemId)}/approve`, null, { action: 'keep_new' })" in text
    assert "post(`/pending/${encodeURIComponent(itemId)}/reject`, null, { add_to_whitelist: false })" in text


def test_admin_dedup_pending_batch_actions_resync_buttons_after_reload() -> None:
    """批量操作 reload 后必须按勾选状态重算按钮, 不能在 finally 里强行重新启用。"""
    text = (ADMIN_DEDUP / "src" / "pages" / "settings" / "pendingTable.js").read_text(encoding="utf-8")
    assert text.count("finally {\n            syncBatchButtons();\n        }\n        return;") >= 2


def test_admin_dedup_monitor_timeline_labels_backend_action_results() -> None:
    """监控行级操作后返回的 action/result 状态必须仍显示状态徽标。"""
    text = (ADMIN_DEDUP / "src" / "pages" / "monitor" / "eventTimeline.js").read_text(encoding="utf-8")
    assert "merge_versions:" in text
    assert "kept_new:" in text
    assert "kept_existing:" in text


def test_admin_dedup_operations_table_labels_backend_success_status() -> None:
    """操作日志后端状态 success 必须显示为中文徽标, 不能把 raw value 露给用户。"""
    text = (ADMIN_DEDUP / "src" / "pages" / "settings" / "operationsTable.js").read_text(encoding="utf-8")
    assert "success:   { text: '已完成', cls: 'success' }" in text


def test_admin_dedup_cron_input_syncs_before_save_reads() -> None:
    """Cron 输入被快速编辑后立即保存时, getter 必须读取当前 DOM 值而不是 debounce 旧缓存。"""
    text = (ADMIN_DEDUP / "src" / "components" / "cronInput.js").read_text(encoding="utf-8")
    assert "function syncFromInput()" in text
    assert "getValue: () => { syncFromInput(); return value; }" in text
    assert "isValid: () => { syncFromInput(); return valid; }" in text


def test_admin_dedup_hero_updates_cta_label_when_target_changes() -> None:
    """切换扫描目标后，Hero 主按钮文案应立即与当前目标同步。"""
    text = (ADMIN_DEDUP / "src" / "components" / "heroStatus.js").read_text(encoding="utf-8")
    assert "state.scan.target = target;" in text
    assert "update();" in text


def test_admin_dedup_scan_sse_uses_business_error_event() -> None:
    """SSE 业务错误必须走 scan_error, EventSource error 只处理连接错误。"""
    text = (ADMIN_DEDUP / "src" / "api" / "scan.js").read_text(encoding="utf-8")
    assert "推 'progress' / 'complete' / 'scan_error' 三种业务 event" in text
    assert "SSE 建立连接失败时会回退轮询" in text
    assert "收到 5 次 onerror" not in text
    assert "es.addEventListener('scan_error'" in text
    assert "const err = new Error(data.message || '扫描任务不存在');" in text
    assert "if (typeof onError === 'function') onError(err);" in text


def test_admin_dedup_confirm_modal_defaults_to_text_body_with_explicit_html_escape_hatch() -> None:
    """通用确认弹窗默认走文本字段, 只有显式 bodyHtml 才写 HTML。"""
    modal = (ADMIN_DEDUP / "src" / "components" / "modal.js").read_text(encoding="utf-8")
    group_drawer = (ADMIN_DEDUP / "src" / "pages" / "duplicates" / "groupDrawer.js").read_text(encoding="utf-8")
    pending_table = (ADMIN_DEDUP / "src" / "pages" / "settings" / "pendingTable.js").read_text(encoding="utf-8")

    assert "export function confirmModal({ title, bodyText, bodyHtml" in modal
    assert "const bodyContent = bodyHtml != null ? bodyHtml : escapeHtml(bodyText || '');" in modal
    assert "<h3>${escapeHtml(title || '确认')}</h3>" in modal
    assert '<div class="modal-body">${bodyContent}</div>' in modal
    assert "body:" not in group_drawer
    assert "bodyText:" in group_drawer
    assert "body:" not in pending_table
    assert "bodyText:" in pending_table


def test_admin_dedup_monitor_detail_modal_marks_html_as_safe() -> None:
    """监控详情弹窗的 HTML 通道必须显式命名 safeHtml。"""
    text = (ADMIN_DEDUP / "src" / "pages" / "monitor" / "eventTimeline.js").read_text(encoding="utf-8")
    assert "const safeHtml = `" in text
    assert "showHtmlModal('监控记录详情', safeHtml);" in text
    assert "function showHtmlModal(title, safeHtml)" in text
    assert "${safeHtml}" in text
    assert "showSimpleModal" not in text
    assert "htmlInner" not in text


def test_dedup_sources_unconfigured_probes_use_business_error_envelope_without_http_400() -> None:
    """数据源选择器的“未配置”探测应返回业务错误 envelope，避免前端留下网络级红错。"""
    text = (ROOT / "services" / "dedup" / "api" / "sources.py").read_text(encoding="utf-8")
    assert 'status_code=200' in text
    assert '"dedup.sources.cloud115_not_configured"' in text
    assert '"dedup.sources.emby_not_configured"' in text


def test_dedup_sources_unconfigured_probes_return_success_false_envelope_with_http_200(monkeypatch) -> None:
    """未配置数据源时应返回 200 + success=false，让 UI 显示业务提示而不是网络级报错。"""

    class _ConfigProvider:
        @staticmethod
        def get_emby_config():
            return "", ""

    class _Bootstrap:
        @staticmethod
        def get_cloud115_client():
            return None

        @staticmethod
        def get_config_provider():
            return _ConfigProvider()

    monkeypatch.setattr(sources_api, "_bootstrap_module", lambda: _Bootstrap)

    with _make_client() as client:
        cloud115 = client.get("/admin/api/dedup/sources/115/downpaths")
        assert cloud115.status_code == 200
        assert cloud115.json()["success"] is False
        assert cloud115.json()["error"]["code"] == "dedup.sources.cloud115_not_configured"

        emby = client.get("/admin/api/dedup/sources/emby/libraries")
        assert emby.status_code == 200
        assert emby.json()["success"] is False
        assert emby.json()["error"]["code"] == "dedup.sources.emby_not_configured"
