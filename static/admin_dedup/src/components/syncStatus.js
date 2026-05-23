// components/syncStatus.js —— 顶栏同步状态 pill
// 与 NSFW (admin_crawler/src/components/syncStatus.js) 行为一致

import { $ } from '../utils/dom.js';

let lastSyncTs = Date.now();
let timer = null;
let onClickFn = null;
let inflight = 0;

// 嵌入模式下把当前状态上报给 dashboard 外壳（协议见 static/admin_dashboard_shell/PROTOCOL.md）
function reportSyncToParent() {
    if (window.parent === window) return;
    const pill = document.getElementById('syncPill');
    if (!pill) return;
    const dot = pill.querySelector('.sync-dot');
    let state = 'ok';
    if (pill.classList.contains('is-err')) state = 'err';
    else if (pill.classList.contains('is-warn')) state = 'warn';
    else if (dot && dot.classList.contains('loading')) state = 'loading';
    const text = pill.querySelector('.sync-text')?.textContent || '';
    try {
        window.parent.postMessage({ source: 'snh-subpage', kind: 'sync', state, text }, '*');
    } catch {}
}

export function initSyncStatus({ onClick } = {}) {
    onClickFn = onClick;
    const pill = $('#syncPill');
    if (!pill) return;
    pill.addEventListener('click', () => {
        if (typeof onClickFn === 'function') onClickFn();
    });
    update();
    if (timer) clearInterval(timer);
    timer = setInterval(update, 30 * 1000);
}

export function markSynced() {
    inflight = Math.max(0, inflight - 1);
    if (inflight > 0) return;
    lastSyncTs = Date.now();
    const pill = $('#syncPill');
    if (pill) pill.classList.remove('is-err', 'is-warn');
    update();
}

export function markLoading() {
    inflight += 1;
    const pill = $('#syncPill');
    const dot = pill && $('.sync-dot', pill);
    const txt = pill && $('.sync-text', pill);
    if (!pill || !dot || !txt) return;
    pill.classList.remove('is-err', 'is-warn');
    dot.className = 'sync-dot loading';
    txt.textContent = '同步中...';
    reportSyncToParent();
}

export function markError(code) {
    inflight = Math.max(0, inflight - 1);
    const pill = $('#syncPill');
    const dot = pill && $('.sync-dot', pill);
    const txt = pill && $('.sync-text', pill);
    if (!pill || !dot || !txt) return;
    pill.classList.add('is-err');
    pill.classList.remove('is-warn');
    dot.className = 'sync-dot err';
    txt.textContent = code ? `失败 · ${code}` : '请求失败';
    reportSyncToParent();
}

function update() {
    const pill = $('#syncPill');
    if (!pill) return;
    const dot = $('.sync-dot', pill);
    const txt = $('.sync-text', pill);
    if (!dot || !txt) return;
    if (pill.classList.contains('is-err')) return; // 错误态保留, 直到再次 markLoading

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

    pill.classList.toggle('is-warn', cls === 'warn');
    dot.className = `sync-dot ${cls}`;
    txt.textContent = cls === 'ok' ? `已同步 · ${label}` : label;
    reportSyncToParent();
}
