// components/dirtyDock.js —— 默认规则页右下"未保存"浮岛
import { $, on } from '../utils/dom.js';

let bound = false;
let onSave = null, onDiscard = null;

export function initDirtyDock(handlers = {}) {
    onSave = handlers.onSave;
    onDiscard = handlers.onDiscard;
    if (bound) return;
    bound = true;
    const dock = $('#hlDirtyDock');
    if (!dock) return;
    on(dock, 'click', (e) => {
        const btn = e.target.closest('button[data-action]');
        if (!btn) return;
        const a = btn.dataset.action;
        if (a === 'save-defaults' && typeof onSave === 'function') onSave();
        else if (a === 'discard-defaults' && typeof onDiscard === 'function') onDiscard();
    });
}

/**
 * 显示/隐藏 + 更新数字
 * @param {number} count - 未保存项数 (0 = 隐藏)
 * @param {number} impact - 预计影响订阅数
 */
export function refreshDirtyDock(count, impact = 0) {
    const dock = $('#hlDirtyDock');
    const cnt = $('#hlDirtyCount');
    const imp = $('#hlImpact');
    if (!dock) return;
    if (cnt) cnt.textContent = String(count);
    if (imp) imp.textContent = String(impact);
    dock.classList.toggle('is-visible', count > 0);
}

export function hideDirtyDock() {
    const dock = $('#hlDirtyDock');
    if (dock) dock.classList.remove('is-visible');
}
