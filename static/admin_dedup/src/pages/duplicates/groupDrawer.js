// pages/duplicates/groupDrawer.js —— 重复组详情抽屉
import { $, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { bytes, num, score as fmtScore } from '../../utils/format.js';
import { Icons } from '../../components/icons.js';
import { openDrawer, closeDrawer } from '../../components/drawer.js';
import { confirmModal } from '../../components/modal.js';
import { toastSuccess, toastError, toastInfo } from '../../components/toast.js';
import * as Groups from '../../api/groups.js';
import * as Files from '../../api/files.js';
import * as Clean from '../../api/clean.js';
import { state } from '../../store/state.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';

const DRAWER_ID = 'groupDrawer';
let _drawerEl = null;
let _currentGroupId = null;
let _onAfterAction = null;

function ensureDrawer() {
    if (_drawerEl) return _drawerEl;
    const el = document.createElement('aside');
    el.id = DRAWER_ID;
    el.className = 'dedup-drawer';
    el.setAttribute('aria-hidden', 'true');
    el.innerHTML = `
        <div class="dedup-drawer-header">
            <div class="dedup-drawer-title" id="drawerTitle">详情</div>
            <button class="icon-btn" id="drawerCloseBtn" aria-label="关闭">${Icons.x}</button>
        </div>
        <div class="dedup-drawer-body" id="drawerBody"></div>
        <div class="dedup-drawer-footer">
            <div class="dedup-drawer-action-bar" id="drawerActions"></div>
        </div>`;
    document.body.appendChild(el);
    _drawerEl = el;
    on($('#drawerCloseBtn', el), 'click', () => closeDrawer());
    return el;
}

function renderSummary(detail) {
    const reclSize = detail.reclaimable_size || detail.total_size || 0;
    return `
        <div class="dedup-drawer-summary">
            <div><b>${escapeHtml(detail.media_title || '(未命名)')}</b></div>
            <div>共 <b>${num(detail.file_count || 0)}</b> 个文件 · 总 <b>${bytes(detail.total_size)}</b> · 可释 <b>${bytes(reclSize)}</b></div>
            ${detail.match_type ? `<div>匹配方式: <b>${escapeHtml(detail.match_type)}</b></div>` : ''}
        </div>`;
}

function renderFile(f, recommendedId) {
    const isRec = f.is_recommended || (recommendedId && f.file_id === recommendedId);
    const meta = [];
    if (f.resolution) meta.push(escapeHtml(f.resolution));
    if (f.codec)      meta.push(escapeHtml(f.codec));
    if (f.audio_format) meta.push(escapeHtml(f.audio_format));
    if (f.subtitle_type) meta.push('字幕: ' + escapeHtml(f.subtitle_type));
    if (f.hdr_type)   meta.push('HDR: ' + escapeHtml(f.hdr_type));
    if (f.release_group) meta.push('@' + escapeHtml(f.release_group));
    return `
        <div class="dedup-file-row ${isRec ? 'recommended' : ''}" data-file-id="${escapeHtml(f.file_id)}">
            <label class="form-check" style="margin-top:2px">
                <input type="checkbox" class="file-check" />
            </label>
            <div class="file-main">
                <div class="file-name">
                    ${isRec ? `<span class="chip accent" style="margin-right:6px">★ 推荐保留</span>` : ''}
                    ${escapeHtml(f.name || '(unnamed)')}
                </div>
                <div class="file-path">${escapeHtml(f.path || '')}</div>
                <div class="file-meta">
                    <span>${bytes(f.size)}</span>
                    <span class="pip">·</span>
                    <span>评分 <b>${fmtScore(f.quality_score)}</b></span>
                    ${meta.length ? '<span class="pip">·</span>' : ''}
                    ${meta.join(' <span class="pip">·</span> ')}
                    ${f.source ? `<span class="pip">·</span><span>${escapeHtml(f.source)}</span>` : ''}
                </div>
            </div>
            <div class="file-actions">
                ${isRec ? '' : `<button class="btn btn-secondary btn-xs" data-act="recommend">设为推荐</button>`}
                <button class="btn btn-ghost btn-xs" data-act="whitelist">${Icons.shield} 加白</button>
                ${isRec ? '' : `<button class="btn btn-danger btn-xs" data-act="clean">${Icons.broom} 清理</button>`}
            </div>
        </div>
    `;
}

function renderActionBar() {
    return `
        <div class="row">
            <button class="btn btn-secondary btn-sm" data-act="export">${Icons.download} 导出</button>
            <button class="btn btn-secondary btn-sm" data-act="batch-whitelist">${Icons.shield} 白名单选中</button>
            <button class="btn btn-danger btn-sm" data-act="clean-selected">${Icons.broom} 清理选中</button>
            <button class="btn btn-primary btn-sm" data-act="clean-recommended">按推荐清理</button>
        </div>
    `;
}

async function loadAndRender(groupId) {
    const taskId = state.scan.jobId || null;
    const body = $('#drawerBody');
    const title = $('#drawerTitle');
    const actions = $('#drawerActions');
    if (body) body.innerHTML = '<div class="empty-state"><p>加载中...</p></div>';
    if (actions) actions.innerHTML = '';
    markLoading();
    try {
        const detail = await Groups.getGroupDetail(groupId, taskId);
        markSynced();
        if (title) title.textContent = detail.media_title || `重复组 ${groupId.slice(0, 8)}`;
        if (body) {
            body.innerHTML = renderSummary(detail) +
                (detail.files || []).map(f => renderFile(f, detail.recommended_file_id)).join('');
        }
        if (actions) actions.innerHTML = renderActionBar();
        bindBodyEvents(detail);
        bindActionBar(detail);
    } catch (err) {
        markError(err.code);
        if (body) body.innerHTML = `<div class="empty-state"><h3>加载失败</h3><p>${escapeHtml(err.message)}</p></div>`;
        toastError(`加载详情失败: ${err.message}`);
    }
}

function getSelectedFileIds() {
    return Array.from(document.querySelectorAll('#drawerBody .file-check:checked'))
        .map(cb => cb.closest('[data-file-id]')?.getAttribute('data-file-id'))
        .filter(Boolean);
}

function bindBodyEvents(detail) {
    const body = $('#drawerBody');
    if (!body) return;
    body.onclick = async (e) => {
        const row = e.target.closest('[data-file-id]');
        const actBtn = e.target.closest('[data-act]');
        if (!row || !actBtn) return;
        const fileId = row.getAttribute('data-file-id');
        const act = actBtn.getAttribute('data-act');
        actBtn.disabled = true;
        try {
            if (act === 'recommend') {
                markLoading();
                await Files.setRecommended(fileId, state.scan.jobId);
                markSynced();
                toastSuccess('已设为推荐');
                await loadAndRender(_currentGroupId);
                if (typeof _onAfterAction === 'function') _onAfterAction();
            } else if (act === 'whitelist') {
                markLoading();
                await Files.whitelistFile(fileId, state.scan.jobId);
                markSynced();
                toastSuccess('已加入白名单');
                await loadAndRender(_currentGroupId);
                if (typeof _onAfterAction === 'function') _onAfterAction();
            } else if (act === 'clean') {
                const ok = await confirmModal({
                    title: '清理该文件?',
                    bodyText: '将移入回收站; 如需移动到指定目录, 请在带目标目录的清理流程中执行。',
                    confirmText: '清理',
                    danger: true,
                });
                if (!ok) return;
                markLoading();
                await Files.cleanFile(fileId, { action: 'trash', task_id: state.scan.jobId });
                markSynced();
                toastSuccess('已清理 1 个文件');
                await loadAndRender(_currentGroupId);
                if (typeof _onAfterAction === 'function') _onAfterAction();
            }
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        } finally {
            actBtn.disabled = false;
        }
    };
}

function bindActionBar(detail) {
    const bar = $('#drawerActions');
    if (!bar) return;
    bar.onclick = async (e) => {
        const btn = e.target.closest('[data-act]');
        if (!btn) return;
        const act = btn.getAttribute('data-act');
        try {
            if (act === 'export') {
                markLoading();
                const data = await Clean.exportDuplicates({ task_id: state.scan.jobId });
                markSynced();
                downloadJSON(data, `dedup-${state.scan.jobId || 'export'}.json`);
                toastInfo('已导出当前扫描结果');
            } else if (act === 'batch-whitelist') {
                const ids = getSelectedFileIds();
                if (!ids.length) { toastInfo('请先勾选文件'); return; }
                markLoading();
                const result = await Files.whitelistFilesBatch(ids, state.scan.jobId);
                markSynced();
                const ok = result.success_count || 0;
                const fail = result.failed_count || 0;
                if (fail) {
                    toastInfo(`已加白 ${ok} 个 · 失败 ${fail} 个`);
                } else {
                    toastSuccess(`已加白 ${ok} 个`);
                }
                await loadAndRender(_currentGroupId);
                if (typeof _onAfterAction === 'function') _onAfterAction();
            } else if (act === 'clean-selected') {
                const ids = getSelectedFileIds();
                if (!ids.length) { toastInfo('请先勾选文件'); return; }
                const ok = await confirmModal({
                    title: `清理选中 ${ids.length} 个文件?`,
                    bodyText: '将移入回收站; 如需移动到指定目录, 请在带目标目录的清理流程中执行。',
                    confirmText: '清理',
                    danger: true,
                });
                if (!ok) return;
                markLoading();
                // 单次 execute: 后端在 ALL_SKIPPED (例如全部命中白名单) / ALL_FAILED 时
                // 返回 4xx + dedup.clean.all_skipped / dedup.clean.failed 错码,
                // 由 catch (err) 统一显示后端 message; 不再前端 preview 守卫.
                const result = await Clean.executeClean({ file_ids: ids, action: 'trash', task_id: state.scan.jobId });
                markSynced();
                toastSuccess(`成功 ${result.success_count} · 失败 ${result.failed_count} · 释放 ${bytes(result.released_size)}`);
                await loadAndRender(_currentGroupId);
                if (typeof _onAfterAction === 'function') _onAfterAction();
            } else if (act === 'clean-recommended') {
                const recommendedId = detail.recommended_file_id;
                if (!recommendedId) { toastInfo('该组没有推荐保留项, 请先指定'); return; }
                const targets = (detail.files || []).filter(f => f.file_id !== recommendedId).map(f => f.file_id);
                if (!targets.length) { toastInfo('没有可清理的非推荐项'); return; }
                const ok = await confirmModal({
                    title: `按推荐清理? 将处理 ${targets.length} 个文件`,
                    bodyText: '保留推荐项, 其余移入回收站。',
                    confirmText: '执行清理',
                    danger: true,
                });
                if (!ok) return;
                markLoading();
                const result = await Clean.executeClean({ file_ids: targets, action: 'trash', task_id: state.scan.jobId });
                markSynced();
                toastSuccess(`成功 ${result.success_count} · 失败 ${result.failed_count} · 释放 ${bytes(result.released_size)}`);
                await loadAndRender(_currentGroupId);
                if (typeof _onAfterAction === 'function') _onAfterAction();
            }
        } catch (err) {
            markError(err.code);
            toastError(err.message);
        }
    };
}

function downloadJSON(data, filename) {
    try {
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
        console.error('export download fail', e);
    }
}

export function initGroupDrawer({ onAfterAction } = {}) {
    _onAfterAction = onAfterAction || null;
    ensureDrawer();
}

export function openGroupDrawer(groupId) {
    ensureDrawer();
    _currentGroupId = groupId;
    openDrawer(DRAWER_ID, { onClose: () => { _currentGroupId = null; } });
    loadAndRender(groupId);
}

export function refreshDrawer() {
    if (_currentGroupId) loadAndRender(_currentGroupId);
}

export function closeGroupDrawer() {
    closeDrawer();
}
