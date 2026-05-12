// pages/builtins.js —— Tab2 发现榜单
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml, escapeAttr } from '../utils/escape.js';
import { state } from '../store/state.js';
import { toast } from '../components/toast.js';
import { showConfirm } from '../components/confirmModal.js';
import { Icons } from '../components/icons.js';
import { inferMeta } from '../utils/listMeta.js';
import * as SubsAPI from '../api/subscriptions.js';
import * as AddSubModal from './builtins/addSubModal.js';

let _onReload = null;

export function init({ reload } = {}) {
    _onReload = reload;
    AddSubModal.initAddSubModal({ onAdded: () => _onReload && _onReload() });
    bindEvents();
}

export function render() {
    const grid = $('#builtinsGrid');
    if (!grid) return;
    if (!state.builtins.length) {
        grid.innerHTML = `<div class="empty-state"><h3>暂无内置榜单</h3></div>`;
        return;
    }
    const subscribed = new Set(state.subs.map(s => s.list_key));
    grid.innerHTML = state.builtins.map(item => renderCard(item, subscribed.has(item.key))).join('');
}

function renderCard(item, isSubscribed) {
    const meta = inferMeta(item.key);
    const icon = Icons[meta.icon] || Icons.fire;
    const badge = isSubscribed
        ? `<span class="builtin-badge subscribed">已订阅</span>`
        : `<span class="builtin-badge available">${escapeHtml(meta.type)}</span>`;
    const actionBtn = isSubscribed
        ? `<button class="btn btn-secondary btn-sm" type="button" data-action="unsub" data-key="${escapeAttr(item.key)}">取消订阅</button>`
        : `<button class="btn btn-primary btn-sm" type="button" data-action="sub" data-key="${escapeAttr(item.key)}" data-url="${escapeAttr(item.url || '')}">${Icons.plus}订阅</button>`;
    return `<article class="builtin-card${isSubscribed ? ' subscribed' : ''}">
        <div class="builtin-card-header">
            <div class="builtin-icon" aria-hidden="true">${icon}</div>
            <div class="builtin-info">
                <div class="builtin-title" title="${escapeAttr(item.title)}">${escapeHtml(item.title)}</div>
                <div class="builtin-key">${escapeHtml(item.key)}</div>
            </div>
            ${badge}
        </div>
        <div class="builtin-actions">
            ${actionBtn}
            <a class="btn btn-ghost btn-sm" href="https://m.douban.com/subject_collection/${escapeAttr(item.key)}/" target="_blank" rel="noopener noreferrer">${Icons.extLink}查看豆瓣</a>
        </div>
    </article>`;
}

function bindEvents() {
    const grid = $('#builtinsGrid');
    if (!grid) return;
    on(grid, 'click', async (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const action = btn.dataset.action;
        const key = btn.dataset.key;
        if (!key) return;
        if (action === 'sub') {
            const chatId = state.prefChatId;
            if (!chatId) { toast('缺少 Chat ID，请先配置 TG_CHAT_ID', 'error'); return; }
            btn.disabled = true;
            const filters = Object.keys(state.defaultRules || {}).length
                ? { auto_rules: state.defaultRules, notify_new_items: true }
                : undefined;
            const res = await SubsAPI.addSubscription({
                chat_id: chatId, list_key: key, url: btn.dataset.url, mode: 'incremental', filters,
            });
            btn.disabled = false;
            if (res.ok) {
                toast('订阅成功', 'success');
                if (_onReload) await _onReload();
            } else {
                toast('订阅失败: ' + (res.detail || ''), 'error');
            }
        } else if (action === 'unsub') {
            const sub = state.subs.find(s => s.list_key === key);
            if (!sub) return;
            const yes = await showConfirm({
                title: '取消订阅',
                message: `确定取消「${sub.list_key}」的订阅？`,
                confirmText: '取消订阅',
                danger: true,
            });
            if (!yes) return;
            btn.disabled = true;
            const res = await SubsAPI.deleteSubscription(sub.chat_id, key);
            btn.disabled = false;
            if (res.ok) {
                toast('已取消订阅', 'success');
                if (_onReload) await _onReload();
            } else {
                toast('取消失败: ' + (res.detail || ''), 'error');
            }
        }
    });
}
