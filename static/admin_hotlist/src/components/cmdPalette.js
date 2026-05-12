// components/cmdPalette.js —— ⌘K 命令面板
// iframe 隔离: dashboard 父页可能也注册了 ⌘K, 我们在内部捕获并 stopPropagation
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { Icons } from './icons.js';
import { openModal, closeModal, setModalCloseHandler } from './modal.js';

const PALETTE_ID = 'cmdPalette';
const _commands = [];
let _input = null;
let _list = null;
let _activeIdx = 0;
let _filtered = [];
let _isOpen = false;

export function registerCmd(cmd) {
    if (!cmd || !cmd.id || typeof cmd.run !== 'function') return;
    if (_commands.find(c => c.id === cmd.id)) return;
    _commands.push({
        section: '操作', icon: 'dots', keywords: [], hint: '', ...cmd,
    });
}

export function unregisterCmd(id) {
    const idx = _commands.findIndex(c => c.id === id);
    if (idx >= 0) _commands.splice(idx, 1);
}

export function open() {
    const overlay = $('#' + PALETTE_ID);
    if (!overlay) return;
    _isOpen = true;
    if (_input) _input.value = '';
    _activeIdx = 0;
    render('');
    openModal(PALETTE_ID);
    setTimeout(() => _input && _input.focus(), 30);
}

export function close() {
    _isOpen = false;
    closeModal(PALETTE_ID);
}

export function toggle() {
    if (_isOpen) close(); else open();
}

function score(cmd, q) {
    if (!q) return 1;
    const text = (cmd.label + ' ' + cmd.section + ' ' + (cmd.keywords || []).join(' ')).toLowerCase();
    const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
    let s = 0;
    for (const t of tokens) {
        if (text.includes(t)) s += 2;
        else return 0;
    }
    return s;
}

function render(q) {
    if (!_list) return;
    _filtered = _commands
        .map(c => ({ c, s: score(c, q) }))
        .filter(x => x.s > 0)
        .sort((a, b) => b.s - a.s)
        .map(x => x.c);
    if (_filtered.length === 0) {
        _list.innerHTML = '<div class="cmd-empty">没有匹配的命令</div>';
        if (_input) _input.removeAttribute('aria-activedescendant');
        return;
    }
    if (_activeIdx >= _filtered.length) _activeIdx = 0;
    const groups = new Map();
    for (const c of _filtered) {
        if (!groups.has(c.section)) groups.set(c.section, []);
        groups.get(c.section).push(c);
    }
    let i = 0;
    let html = '';
    for (const [sec, items] of groups) {
        html += `<div class="cmd-section-title" role="presentation">${escapeHtml(sec)}</div>`;
        for (const c of items) {
            const isActive = i === _activeIdx;
            const cls = isActive ? 'cmd-item active' : 'cmd-item';
            html += `<div class="${cls}" id="cmd-item-${i}" role="option" aria-selected="${isActive}" data-idx="${i}" data-id="${escapeHtml(c.id)}">
                ${Icons[c.icon] || Icons.dots}
                <span class="cmd-item-label">${escapeHtml(c.label)}</span>
                ${c.hint ? `<span class="cmd-item-hint">${escapeHtml(c.hint)}</span>` : ''}
            </div>`;
            i++;
        }
    }
    _list.innerHTML = html;
    if (_input) _input.setAttribute('aria-activedescendant', `cmd-item-${_activeIdx}`);
}

function execute(cmd) {
    close();
    setTimeout(() => {
        try { cmd.run(); } catch (e) { console.error('[cmd]', cmd.id, e); }
    }, 60);
}

export function initCmdPalette() {
    const overlay = $('#' + PALETTE_ID);
    if (!overlay) return;
    _input = $('#cmdInput');
    _list  = $('#cmdList');
    if (!_input || !_list) return;
    setModalCloseHandler(overlay, () => { _isOpen = false; });

    on(_input, 'input', () => {
        _activeIdx = 0;
        render(_input.value.trim());
    });
    on(_input, 'keydown', (e) => {
        if (e.key === 'ArrowDown') {
            e.preventDefault();
            _activeIdx = Math.min(_filtered.length - 1, _activeIdx + 1);
            render(_input.value.trim());
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            _activeIdx = Math.max(0, _activeIdx - 1);
            render(_input.value.trim());
        } else if (e.key === 'Enter') {
            e.preventDefault();
            const cmd = _filtered[_activeIdx];
            if (cmd) execute(cmd);
        } else if (e.key === 'Escape') {
            e.preventDefault();
            close();
        }
    });
    on(_list, 'click', (e) => {
        const item = e.target.closest('.cmd-item');
        if (!item) return;
        const id = item.getAttribute('data-id');
        const cmd = _commands.find(c => c.id === id);
        if (cmd) execute(cmd);
    });
    on(_list, 'mousemove', (e) => {
        const item = e.target.closest('.cmd-item');
        if (!item) return;
        const idx = Number(item.getAttribute('data-idx'));
        if (Number.isFinite(idx) && idx !== _activeIdx) {
            _activeIdx = idx;
            $$('.cmd-item', _list).forEach((el, i) => {
                const a = i === idx;
                el.classList.toggle('active', a);
                el.setAttribute('aria-selected', a ? 'true' : 'false');
            });
            if (_input) _input.setAttribute('aria-activedescendant', `cmd-item-${idx}`);
        }
    });

    // 全局 ⌘K —— 在 capture 阶段拦截, 避免 dashboard 父页/iframe 链上其它处理冲突
    on(document, 'keydown', (e) => {
        if ((e.metaKey || e.ctrlKey) && e.key && e.key.toLowerCase() === 'k') {
            e.preventDefault();
            e.stopPropagation();
            toggle();
        }
    }, true);

    const trigger = $('#cmdBar');
    if (trigger) on(trigger, 'click', () => toggle());
}
