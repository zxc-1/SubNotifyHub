import { $ } from '../utils/dom.js';
import { formatCacheAge } from '../utils/format.js';

let lastSyncTs = Date.now();
let timer = null;
let onClickFn = null;

function update() {
    const pill = $('#syncPill');
    const dot = pill?.querySelector('.sync-dot');
    const txt = pill?.querySelector('.sync-text');
    if (!pill || !dot || !txt) return;

    const ms = Date.now() - lastSyncTs;
    const min = Math.floor(ms / 60000);
    let cls = 'ok';
    if (min >= 30) cls = 'err';
    else if (min >= 5) cls = 'warn';
    pill.classList.toggle('is-err', cls === 'err');
    pill.classList.toggle('is-warn', cls === 'warn');
    dot.className = `sync-dot ${cls}`;
    txt.textContent = cls === 'ok' ? `已同步 · ${formatCacheAge(lastSyncTs)}` : formatCacheAge(lastSyncTs);
}

export function initSyncStatus({ onClick, initialTimestamp } = {}) {
    onClickFn = onClick;
    lastSyncTs = Number(initialTimestamp) || Date.now();
    const pill = $('#syncPill');
    if (!pill) return;
    pill.addEventListener('click', () => {
        if (typeof onClickFn === 'function') onClickFn();
    });
    update();
    if (timer) window.clearInterval(timer);
    timer = window.setInterval(update, 30000);
}

export function setLastSyncTimestamp(timestamp) {
    lastSyncTs = Number(timestamp) || Date.now();
    update();
}

export function markSynced(timestamp = Date.now()) {
    lastSyncTs = Number(timestamp) || Date.now();
    update();
}

export function markLoading() {
    const pill = $('#syncPill');
    const dot = pill?.querySelector('.sync-dot');
    const txt = pill?.querySelector('.sync-text');
    if (!pill || !dot || !txt) return;
    pill.classList.remove('is-err', 'is-warn');
    dot.className = 'sync-dot loading';
    txt.textContent = '同步中...';
}
