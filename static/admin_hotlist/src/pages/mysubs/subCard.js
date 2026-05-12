// pages/mysubs/subCard.js —— 单订阅卡渲染
import { escapeHtml, escapeAttr } from '../../utils/escape.js';
import { relativeTime, ratingClass } from '../../utils/format.js';
import { getListTitle } from '../../utils/listMeta.js';
import { renderPosterStrip } from '../../components/posterStrip.js';
import { renderRuleChips } from '../../components/ruleChipGroup.js';
import { deriveStatus } from '../../components/statusPill.js';

/**
 * @param {Object} sub        - subscription 记录
 * @param {Object} ctx        - { snapshot, ignoreCount, builtins, prefersInherit }
 * @returns {string} 卡片 HTML
 */
export function renderSubCard(sub, ctx = {}) {
    const filters = sub.filters || {};
    const rules = filters.auto_rules || {};
    const snapshot = ctx.snapshot || null;
    const status = deriveStatus(sub, snapshot);
    const title = getListTitle(sub.list_key, snapshot, ctx.builtins);
    const lastTime = snapshot?.last_success_ts ? relativeTime(snapshot.last_success_ts) : '从未';
    const ignoreCount = Number(ctx.ignoreCount || 0);
    const mode = sub.mode === 'digest' ? 'digest' : 'incremental';
    const modeLabel = mode === 'digest' ? '每日摘要' : '增量推送';

    const stripHtml = renderPosterStrip(snapshot?.last_items, { count: 3 });
    const rulesHtml = renderRuleChips(rules, { inheritedFallback: true, inheritedAction: 'goto-defaults' });

    const meta = [
        `<span>Chat ${escapeHtml(String(sub.chat_id))}</span>`,
        `<span class="dot">·</span>`,
        `<span class="mode-${mode}">${modeLabel}</span>`,
        `<span class="dot">·</span>`,
        `<span title="最近成功时间">更新 ${escapeHtml(lastTime)}</span>`,
    ].join('');

    const stats = renderStats(snapshot, ignoreCount);

    return `
    <article class="sub-card" data-key="${escapeAttr(sub.list_key)}" data-chat="${escapeAttr(String(sub.chat_id))}" data-status="${status}">
        <span class="sub-card-status-bar ${status}" aria-hidden="true"></span>
        ${ignoreCount ? `<span class="sub-card-badge" title="累计已忽略">${ignoreCount} 已忽略</span>` : ''}
        <header class="sub-card-header">
            <div class="sub-card-info">
                <div class="sub-card-title" title="${escapeAttr(title)}">${escapeHtml(title)}</div>
                <div class="sub-card-meta">${meta}</div>
            </div>
        </header>
        ${stripHtml}
        ${rulesHtml}
        ${stats}
        <div class="sub-card-actions">
            <button class="btn-icon" type="button" data-action="backfill" aria-label="立即补抓" title="立即补抓">
                <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>
            </button>
            <button class="btn-icon" type="button" data-action="edit-rules" aria-label="编辑规则" title="编辑规则">
                <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-5"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
            </button>
            <button class="btn-icon" type="button" data-action="view-items" aria-label="查看条目" title="查看条目">
                <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
            </button>
            <button class="btn-icon danger" type="button" data-action="delete" aria-label="删除订阅" title="删除订阅">
                <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-2 14a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"/></svg>
            </button>
        </div>
    </article>`;
}

function renderStats(snapshot, ignoreCount) {
    if (!snapshot) return '';
    const lastItemCount = (snapshot.last_items && snapshot.last_items.length) || 0;
    const errCount = Number(snapshot.recent_error_count || (snapshot.last_error_ts ? 1 : 0)) || 0;
    if (!lastItemCount && !ignoreCount && !errCount) return '';
    return `<div class="sub-card-stats">
        <span><b>${lastItemCount}</b> 命中</span>
        ${ignoreCount ? `<span class="ignore"><b>${ignoreCount}</b> 忽略</span>` : ''}
        ${errCount ? `<span class="error"><b>${errCount}</b> 错误</span>` : ''}
    </div>`;
}

export { ratingClass };
