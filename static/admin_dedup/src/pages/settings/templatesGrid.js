// pages/settings/templatesGrid.js —— 规则模板网格 + 应用 / 删除
import { $, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { Icons } from '../../components/icons.js';
import { state } from '../../store/state.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError } from '../../components/toast.js';
import { confirmModal } from '../../components/modal.js';
import * as Templates from '../../api/templates.js';

let _root = null;

export function renderTemplatesGrid(containerSelector) {
    _root = $(containerSelector);
    if (!_root) return;
    _root.classList.add('templates-grid-card');
    _root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.layers} <span>规则模板</span></div>
                <div class="dedup-card-actions">
                    <button class="btn btn-ghost btn-sm" data-act="refresh">${Icons.refresh}</button>
                </div>
            </div>
            <div class="dedup-card-body">
                <div class="templates-grid" id="templatesGridList"></div>
            </div>
        </div>
    `;
    on(_root, 'click', handleClick);
}

function renderItem(t, isActive) {
    return `
        <article class="template-card ${isActive ? 'is-active' : ''}" data-name="${escapeHtml(t.name)}">
            <div class="tc-head">
                <div class="tc-title">
                    ${t.is_builtin ? `<span class="chip" title="内置">内置</span>` : `<span class="chip accent">自定义</span>`}
                    <span class="tc-name">${escapeHtml(t.display_name || t.name)}</span>
                </div>
                ${isActive ? `<span class="chip success" title="当前生效">${Icons.check} 当前</span>` : ''}
            </div>
            <p class="tc-desc">${escapeHtml(t.description || '—')}</p>
            <div class="tc-actions">
                ${isActive ? `<button class="btn btn-secondary btn-xs" disabled>已生效</button>`
                            : `<button class="btn btn-primary btn-xs" data-act="apply">应用</button>`}
                ${!t.is_builtin ? `<button class="btn btn-ghost btn-xs" data-act="delete">${Icons.trash}</button>` : ''}
            </div>
        </article>
    `;
}

export async function reload() {
    const list = $('#templatesGridList');
    if (!list) return;
    list.innerHTML = '<div class="empty-state"><p>加载中…</p></div>';
    markLoading();
    try {
        const data = await Templates.listTemplates();
        markSynced();
        const items = data.templates || [];
        const activeName = data.active_template;
        state.settings.templates = items;
        state.settings.activeTemplate = activeName;
        list.innerHTML = items.length
            ? items.map(t => renderItem(t, t.name === activeName)).join('')
            : '<div class="empty-state"><h3>暂无模板</h3></div>';
    } catch (err) {
        markError(err.code);
        list.innerHTML = `<div class="empty-state"><h3>加载失败</h3><p>${escapeHtml(err.message)}</p></div>`;
        toastError(`加载模板失败: ${err.message}`);
    }
}

async function handleClick(e) {
    const card = e.target.closest('.template-card');
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');
    if (act === 'refresh') return reload();
    if (!card) return;
    const name = card.getAttribute('data-name');
    btn.disabled = true;
    try {
        if (act === 'apply') {
            markLoading();
            const res = await Templates.setActive(name);
            markSynced();
            toastSuccess(res.message || `已应用: ${res.display_name}`);
            await reload();
        } else if (act === 'delete') {
            const ok = await confirmModal({
                title: `删除模板 "${name}"?`,
                bodyText: '该操作不可撤销。',
                confirmText: '删除',
                danger: true,
            });
            if (!ok) return;
            markLoading();
            await Templates.deleteTemplate(name);
            markSynced();
            toastSuccess('模板已删除');
            await reload();
        }
    } catch (err) {
        markError(err.code);
        toastError(err.message);
    } finally {
        btn.disabled = false;
    }
}
