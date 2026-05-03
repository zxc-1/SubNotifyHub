// 命令面板（⌘K）：Spotlight 风格
// - 输入模糊匹配命令名 + 海报标题
// - ↑↓ 选择，Enter 执行，Esc 关闭
import { $, $$, on } from '../utils/dom.js';
import { Icons } from './icons.js';

let isOpen = false;
let activeIdx = 0;
let currentItems = [];
let commands = [];      // 静态命令
let getPosters = () => [];

const overlayEl = () => $('#cmdPalette');
const inputEl   = () => $('#cmdInput');
const listEl    = () => $('#cmdList');

export function initCmdPalette({ commands: cmds, posters }) {
    commands = cmds || [];
    getPosters = posters || (() => []);

    on(inputEl(), 'input', renderList);
    on(inputEl(), 'keydown', handleKey);

    // 点击 cmd-bar 打开
    on($('#cmdBar'), 'click', open);

    // 列表项点击
    on(listEl(), 'click', (e) => {
        const item = e.target.closest('.cmd-item');
        if (!item) return;
        const idx = Number(item.dataset.idx);
        execute(currentItems[idx]);
    });

    // overlay 点空白关闭
    on(overlayEl(), 'click', (e) => {
        if (e.target === overlayEl()) close();
    });
}

export function open() {
    if (isOpen) return;
    isOpen = true;
    overlayEl().classList.add('open');
    inputEl().value = '';
    activeIdx = 0;
    renderList();
    setTimeout(() => inputEl().focus(), 30);
}

export function close() {
    if (!isOpen) return;
    isOpen = false;
    overlayEl().classList.remove('open');
    inputEl().blur();
}

export function toggle() {
    isOpen ? close() : open();
}

function handleKey(e) {
    if (e.key === 'Escape') { e.preventDefault(); close(); return; }
    if (e.key === 'ArrowDown') {
        e.preventDefault();
        activeIdx = Math.min(currentItems.length - 1, activeIdx + 1);
        updateActive();
    } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        activeIdx = Math.max(0, activeIdx - 1);
        updateActive();
    } else if (e.key === 'Enter') {
        e.preventDefault();
        execute(currentItems[activeIdx]);
    }
}

function fuzzyMatch(s, q) {
    if (!q) return true;
    const a = s.toLowerCase();
    const b = q.toLowerCase();
    return a.includes(b);
}

function renderList() {
    const q = inputEl().value.trim();
    const list = listEl();

    // 命令组
    const matchedCmds = commands.filter(c => fuzzyMatch(c.label, q) || (c.keywords || []).some(k => fuzzyMatch(k, q)));

    // 海报组（仅当输入了关键词且至少 2 字符时搜索海报）
    let matchedPosters = [];
    if (q.length >= 2) {
        matchedPosters = getPosters()
            .filter(p => fuzzyMatch(p.title, q) || String(p.tid).includes(q))
            .slice(0, 6)
            .map(p => ({
                kind: 'poster',
                label: p.title,
                small: `${p.source} · TID ${p.tid}`,
                icon: Icons.circle,
                action: () => {
                    close();
                    document.dispatchEvent(new CustomEvent('cmd:open-poster', { detail: { id: p.id } }));
                },
            }));
    }

    currentItems = [...matchedCmds, ...matchedPosters];
    activeIdx = 0;

    if (!currentItems.length) {
        list.innerHTML = `<div class="cmd-empty">没有匹配的命令或内容</div>`;
        return;
    }

    let html = '';
    if (matchedCmds.length) {
        html += `<div class="cmd-section-label">命令</div>`;
        matchedCmds.forEach((c, i) => {
            html += renderItem(c, i);
        });
    }
    if (matchedPosters.length) {
        html += `<div class="cmd-section-label">海报</div>`;
        matchedPosters.forEach((p, i) => {
            html += renderItem(p, matchedCmds.length + i);
        });
    }
    list.innerHTML = html;
    updateActive();
}

function renderItem(item, idx) {
    const sc = item.shortcut
        ? `<span class="cmd-shortcut">${item.shortcut.split(' ').map(k => `<kbd>${k}</kbd>`).join('')}</span>`
        : '';
    const small = item.small ? `<small>${item.small}</small>` : '';
    return `
        <div class="cmd-item" id="cmd-item-${idx}" data-idx="${idx}" role="option" aria-selected="false">
            <span class="cmd-icon">${item.icon || Icons.circle}</span>
            <span class="cmd-label">${escapeHtml(item.label)}${small}</span>
            ${sc}
        </div>
    `;
}

function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function updateActive() {
    const items = $$('.cmd-item', listEl());
    items.forEach((el, i) => {
        const on = i === activeIdx;
        el.classList.toggle('is-active', on);
        el.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    const active = items[activeIdx];
    if (active) {
        active.scrollIntoView({ block: 'nearest' });
        inputEl().setAttribute('aria-activedescendant', active.id);
    } else {
        inputEl().removeAttribute('aria-activedescendant');
    }
}

function execute(item) {
    if (!item || typeof item.action !== 'function') return;
    item.action();
    if (item.kind !== 'poster') close();
}
