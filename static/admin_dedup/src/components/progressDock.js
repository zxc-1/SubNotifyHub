// components/progressDock.js —— 扫描/清理进度浮岛 (右下)
import { $, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { Icons } from './icons.js';
import { num, bytes } from '../utils/format.js';

const DOCK_ID = 'progressDock';
let _el = null;
let _onCancel = null;
let _onPause = null;
let _onResume = null;
let _onView = null;
let _hideTimer = null;

function ensureDock() {
    if (_el) return _el;
    const el = document.createElement('div');
    el.id = DOCK_ID;
    el.className = 'progress-dock';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.innerHTML = `
        <div class="progress-dock-header">
            <div class="progress-dock-title">
                <span class="dot"></span>
                <span class="title-text">扫描中</span>
            </div>
            <button class="icon-btn" data-act="close" aria-label="关闭">${Icons.x}</button>
        </div>
        <div class="progress-dock-body">
            <div class="progress-dock-line">
                <span class="left">已扫 0</span>
                <span class="right">--</span>
            </div>
            <div class="progress-dock-bar"><i style="width:0%"></i></div>
            <div class="progress-dock-meta">准备中...</div>
        </div>
        <div class="progress-dock-actions">
            <button class="btn btn-ghost btn-sm" data-act="pause" hidden>${Icons.pause} 暂停</button>
            <button class="btn btn-secondary btn-sm" data-act="resume" hidden>${Icons.play} 继续</button>
            <button class="btn btn-secondary btn-sm" data-act="view" hidden>${Icons.list} 查看结果</button>
            <button class="btn btn-danger btn-sm" data-act="cancel">${Icons.x} 取消</button>
        </div>`;
    document.body.appendChild(el);
    _el = el;

    on(el, 'click', (e) => {
        const act = e.target.closest('[data-act]')?.getAttribute('data-act');
        if (!act) return;
        if (act === 'close')  hide();
        else if (act === 'cancel' && typeof _onCancel === 'function') _onCancel();
        else if (act === 'pause' && typeof _onPause === 'function')   _onPause();
        else if (act === 'resume' && typeof _onResume === 'function') _onResume();
        else if (act === 'view' && typeof _onView === 'function')     _onView();
    });
    return el;
}

export function showDock({ title = '扫描中', onCancel, onPause, onResume, onView } = {}) {
    const el = ensureDock();
    _onCancel = onCancel || null;
    _onPause = onPause || null;
    _onResume = onResume || null;
    _onView = onView || null;
    el.querySelector('.title-text').textContent = title;
    el.classList.add('show');
    if (_hideTimer) { clearTimeout(_hideTimer); _hideTimer = null; }
}

export function hide() {
    if (!_el) return;
    _el.classList.remove('show');
    if (_hideTimer) { clearTimeout(_hideTimer); _hideTimer = null; }
}

/**
 * 更新进度
 * @param {Object} data {
 *   status, progress (0-100 or 0-1),
 *   scanned_count, total_count, current_path,
 *   duplicate_groups, duplicate_files, reclaimable_size
 * }
 */
export function updateDock(data = {}) {
    const el = ensureDock();
    let pct = data.progress;
    if (pct == null) pct = 0;
    if (pct <= 1) pct = pct * 100;
    pct = Math.max(0, Math.min(100, pct));

    const left = el.querySelector('.progress-dock-line .left');
    const right = el.querySelector('.progress-dock-line .right');
    const bar = el.querySelector('.progress-dock-bar > i');
    const meta = el.querySelector('.progress-dock-meta');

    if (left)  left.textContent  = `已扫 ${num(data.scanned_count || 0)}${data.total_count ? ' / ' + num(data.total_count) : ''}`;
    if (right) right.textContent = `${pct.toFixed(0)}%`;
    if (bar)   bar.style.width   = pct + '%';

    let metaText = '';
    if (data.current_path) metaText = data.current_path;
    if (data.duplicate_groups) metaText += `${metaText ? ' · ' : ''}${data.duplicate_groups} 组重复`;
    if (data.reclaimable_size) metaText += `${metaText ? ' · ' : ''}可释 ${bytes(data.reclaimable_size)}`;
    if (meta) meta.textContent = metaText || '执行中...';

    // 状态切换 actions 显示
    const status = String(data.status || '').toLowerCase();
    const pauseBtn = el.querySelector('[data-act="pause"]');
    const resumeBtn = el.querySelector('[data-act="resume"]');
    const cancelBtn = el.querySelector('[data-act="cancel"]');
    const viewBtn = el.querySelector('[data-act="view"]');
    const dot = el.querySelector('.dot');
    const titleText = el.querySelector('.title-text');

    if (pauseBtn) pauseBtn.hidden = !(status === 'running' && _onPause);
    if (resumeBtn) resumeBtn.hidden = !(status === 'paused' && _onResume);
    if (cancelBtn) cancelBtn.hidden = !(status === 'running' || status === 'paused' || status === 'queued');
    if (viewBtn)   viewBtn.hidden  = !(status === 'completed' || status === 'done');

    if (status === 'completed' || status === 'done') {
        if (dot) dot.style.background = 'var(--state-success)';
        if (titleText) titleText.textContent = '扫描完成';
        // 60s 后自动隐藏
        if (_hideTimer) clearTimeout(_hideTimer);
        _hideTimer = setTimeout(hide, 60_000);
    } else if (status === 'failed') {
        if (dot) dot.style.background = 'var(--state-error)';
        if (titleText) titleText.textContent = '扫描失败';
    } else if (status === 'cancelled') {
        if (dot) dot.style.background = 'var(--faint)';
        if (titleText) titleText.textContent = '已取消';
        if (_hideTimer) clearTimeout(_hideTimer);
        _hideTimer = setTimeout(hide, 4000);
    } else if (status === 'paused') {
        if (dot) dot.style.background = 'var(--state-warning)';
        if (titleText) titleText.textContent = '已暂停';
    } else {
        if (dot) dot.style.background = 'var(--accent)';
        if (titleText) titleText.textContent = '扫描中';
    }
}
