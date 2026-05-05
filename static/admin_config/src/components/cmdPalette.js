// 命令面板（⌘K）：与 admin_crawler 同行为 + 支持字段直跳
import { $, $$, on } from '../utils/dom.js';
import { Icons } from './icons.js';
import { escapeHtml } from '../utils/escape.js';

let isOpen = false;
let activeIdx = 0;
let currentItems = [];
let commands = [];
let getFields = () => [];

const overlayEl = () => $('#cmdPalette');
const inputEl   = () => $('#cmdInput');
const listEl    = () => $('#cmdList');

export function initCmdPalette({ commands: cmds, fields }) {
    commands = cmds || [];
    getFields = fields || (() => []);

    on(inputEl(), 'input', renderList);
    on(inputEl(), 'keydown', handleKey);
    on($('#cmdBar'), 'click', open);
    on(listEl(), 'click', (e) => {
        const item = e.target.closest('.cmd-item');
        if (!item) return;
        execute(currentItems[Number(item.dataset.idx)]);
    });
    on(overlayEl(), 'click', (e) => {
        if (e.target === overlayEl()) close();
    });
}

export function open() {
    if (isOpen) return;
    isOpen = true;
    const o = overlayEl();
    if (!o) return;
    o.classList.add('open');
    inputEl().value = '';
    inputEl().setAttribute('aria-expanded', 'true');
    activeIdx = 0;
    renderList();
    setTimeout(() => inputEl().focus(), 30);
}

export function close() {
    if (!isOpen) return;
    isOpen = false;
    const o = overlayEl();
    if (o) o.classList.remove('open');
    const i = inputEl();
    if (i) {
        i.setAttribute('aria-expanded', 'false');
        i.removeAttribute('aria-activedescendant');
        i.blur();
    }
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
    return String(s).toLowerCase().includes(q.toLowerCase());
}

function renderList() {
    const q = inputEl().value.trim();
    const list = listEl();

    const matchedCmds = commands.filter(c =>
        fuzzyMatch(c.label, q) || (c.keywords || []).some(k => fuzzyMatch(k, q))
    );

    let matchedFields = [];
    if (q.length >= 1) {
        matchedFields = getFields()
            .filter(f =>
                fuzzyMatch(f.label, q) ||
                fuzzyMatch(f.id, q) ||
                fuzzyMatch(f.serviceName, q)
            )
            .slice(0, 10)
            .map(f => ({
                kind: 'field',
                label: f.label,
                small: `${f.serviceName} · ${f.id}`,
                icon: Icons.search,
                action: () => {
                    close();
                    document.dispatchEvent(new CustomEvent('cmd:focus-field', {
                        detail: { fieldId: f.id, service: f.service }
                    }));
                },
            }));
    }

    currentItems = [...matchedCmds, ...matchedFields];
    activeIdx = 0;

    if (!currentItems.length) {
        list.innerHTML = `<div class="cmd-empty">没有匹配的命令或字段</div>`;
        return;
    }

    let html = '';
    if (matchedCmds.length) {
        html += `<div class="cmd-section-label">命令</div>`;
        matchedCmds.forEach((c, i) => { html += renderItem(c, i); });
    }
    if (matchedFields.length) {
        html += `<div class="cmd-section-label">字段</div>`;
        matchedFields.forEach((f, i) => { html += renderItem(f, matchedCmds.length + i); });
    }
    list.innerHTML = html;
    updateActive();
}

function renderItem(item, idx) {
    const sc = item.shortcut
        ? `<span class="cmd-shortcut">${item.shortcut.split(' ').map(k => `<kbd>${k}</kbd>`).join('')}</span>`
        : '';
    const small = item.small ? `<small>${escapeHtml(item.small)}</small>` : '';
    return `
        <div class="cmd-item" id="cmd-item-${idx}" data-idx="${idx}" role="option" aria-selected="false">
            <span class="cmd-icon">${item.icon || Icons.circle}</span>
            <span class="cmd-label">${escapeHtml(item.label)}${small}</span>
            ${sc}
        </div>
    `;
}

function updateActive() {
    const items = $$('.cmd-item', listEl());
    items.forEach((el, i) => {
        const isActive = i === activeIdx;
        el.classList.toggle('is-active', isActive);
        el.setAttribute('aria-selected', isActive ? 'true' : 'false');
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
    if (item.kind !== 'field') close();
}
