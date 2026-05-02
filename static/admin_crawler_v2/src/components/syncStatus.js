// 顶栏同步状态 pill：根据"上次刷新时间"计算文案与色阶
import { $ } from '../utils/dom.js';

let lastSyncTs = Date.now();
let timer = null;
let onClickFn = null;

export function initSyncStatus({ onClick } = {}) {
    onClickFn = onClick;
    const pill = $('#syncPill');
    if (!pill) return;
    pill.addEventListener('click', () => {
        if (typeof onClickFn === 'function') onClickFn();
    });
    update();
    timer = setInterval(update, 30 * 1000); // 每 30 秒刷新一次文案
}

export function markSynced() {
    lastSyncTs = Date.now();
    const pill = $('#syncPill');
    if (pill) pill.classList.remove('is-err', 'is-warn');
    update();
}

export function markLoading() {
    const pill = $('#syncPill');
    const dot = $('.sync-dot', pill);
    const txt = $('.sync-text', pill);
    if (!pill || !dot || !txt) return;
    pill.classList.remove('is-err', 'is-warn');
    dot.className = 'sync-dot loading';
    txt.textContent = '同步中...';
}

export function markError(msg = '同步失败 · 重试') {
    const pill = $('#syncPill');
    const dot = $('.sync-dot', pill);
    const txt = $('.sync-text', pill);
    if (!pill || !dot || !txt) return;
    pill.classList.remove('is-warn');
    pill.classList.add('is-err');
    dot.className = 'sync-dot err';
    txt.textContent = msg;
}

function update() {
    const pill = $('#syncPill');
    const dot = $('.sync-dot', pill);
    const txt = $('.sync-text', pill);
    if (!pill || !dot || !txt) return;

    const ms  = Date.now() - lastSyncTs;
    const sec = Math.floor(ms / 1000);
    const min = Math.floor(sec / 60);
    const hr  = Math.floor(min / 60);

    let label;
    let cls;
    if (sec < 30)        { label = '刚刚';          cls = 'ok'; }
    else if (sec < 60)   { label = `${sec} 秒前`;   cls = 'ok'; }
    else if (min < 5)    { label = `${min} 分钟前`; cls = 'ok'; }
    else if (min < 30)   { label = `${min} 分钟前`; cls = 'warn'; }
    else if (min < 60)   { label = `${min} 分钟前`; cls = 'warn'; }
    else if (hr < 24)    { label = `${hr} 小时前`;  cls = 'err'; }
    else                 { label = '数据过时';      cls = 'err'; }

    pill.classList.toggle('is-err', cls === 'err');
    pill.classList.toggle('is-warn', cls === 'warn');
    dot.className = `sync-dot ${cls}`;
    txt.textContent = cls === 'ok' ? `已同步 · ${label}` : label;
}
