// Dirty Dock：右下浮动未保存抽屉
import { $, on } from '../utils/dom.js';

let bound = false;
let onSave = null, onDiscard = null, onDiff = null;

export function initDirtyDock(handlers = {}) {
    onSave = handlers.onSave;
    onDiscard = handlers.onDiscard;
    onDiff = handlers.onDiff;
    if (bound) return;
    bound = true;
    const dock = $('#dirtyDock');
    if (!dock) return;
    on(dock, 'click', (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const a = btn.dataset.action;
        if (a === 'save-config' && typeof onSave === 'function') onSave();
        else if (a === 'discard' && typeof onDiscard === 'function') onDiscard();
        else if (a === 'open-diff' && typeof onDiff === 'function') onDiff();
    });
}

export function refreshDirtyDock(count) {
    const dock = $('#dirtyDock');
    const cnt = $('#dirtyCount');
    if (!dock) return;
    if (cnt) cnt.textContent = String(count);
    dock.classList.toggle('is-visible', count > 0);
}
