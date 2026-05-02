import { $ } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { taskHealth } from '../components/healthPill.js';
import { Icons } from '../components/icons.js';

function rankSpark(data, cls) {
    if (!data || !data.length) return '';
    const max = Math.max(1, ...data);
    return `<div class="rank-spark ${cls}">${data.map(v => {
        const h = Math.max(2, (v / max) * 100);
        return v === 0
            ? `<span class="bar zero"></span>`
            : `<span class="bar" style="height:${h}%"></span>`;
    }).join('')}</div>`;
}

// 奖牌：1/2/3 数字 + 金/银/铜渐变
function medal(kind, num) {
    if (kind === 'top') {
        return `<span class="icon-medal m${num}" aria-label="排名 ${num}">${num}</span>`;
    }
    if (kind === 'warn') {
        return `<span class="icon-medal warn" aria-label="待修复"><span class="icon">${Icons.alertTri}</span></span>`;
    }
    return `<span class="icon-medal idle" aria-label="未启用"><span class="icon">${Icons.circle}</span></span>`;
}

export function renderRankList(targetSel, tasks) {
    const items = tasks.map(t => ({ task: t, h: taskHealth(t) }));
    const numeric = items.filter(x => typeof x.h.score === 'number');
    const idle    = items.filter(x => typeof x.h.score !== 'number');
    const sorted  = numeric.slice().sort((a, b) => b.h.score - a.h.score);

    const top    = sorted.slice(0, 3);
    const bottom = sorted.slice(-3).reverse();
    const topIds = new Set(top.map(x => x.task.id));
    const bottomFiltered = bottom.filter(x => !topIds.has(x.task.id));

    const renderItem = (x, medalHtml) => `
        <div class="rank-item" data-task-id="${x.task.id}" tabindex="0" role="button" aria-label="跳转到任务 ${escapeHtml(x.task.name)}">
            ${medalHtml}
            <span class="rank-name">${escapeHtml(x.task.name)}</span>
            ${rankSpark(x.task.spark, x.h.cls)}
            <span class="health-pill ${x.h.cls}">${x.h.score}</span>
        </div>
    `;

    let html = '';
    if (top.length) {
        html += `<div class="rank-section-label">TOP ${top.length} · 健康</div>`;
        html += top.map((x, i) => renderItem(x, medal('top', i + 1))).join('');
    }
    if (bottomFiltered.length) {
        html += `<div class="rank-section-label">待修复</div>`;
        html += bottomFiltered.map(x => renderItem(x, medal('warn'))).join('');
    }
    if (idle.length) {
        html += `<div class="rank-section-label">未启用</div>`;
        html += idle.map(x => renderItem(x, medal('idle'))).join('');
    }
    if (!html) {
        html = `<div class="rank-empty">
            <span class="icon" style="font-size:36px;color:var(--faint)">${Icons.circle}</span>
            <div>暂无任务</div>
            <button class="btn btn-primary btn-sm" data-act="new-task">新建第一个任务</button>
        </div>`;
    }
    $(targetSel).innerHTML = html;
}
