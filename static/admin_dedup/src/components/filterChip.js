// components/filterChip.js —— 通用 chip + popover 多选/单选筛选器
// 用法:
//   const chip = createFilterChip(rootEl, {
//       label: '来源', options: [{value, label}], multi: false,
//       onChange: (value) => {...}
//   });
//   chip.setValue(...)
import { $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { Icons } from './icons.js';

let _zCounter = 0;

export function createFilterChip(containerEl, opts) {
    const { label, options = [], multi = false, defaultValue = (multi ? [] : ''), onChange } = opts;
    const chipId = 'fc-' + (++_zCounter) + '-' + Math.random().toString(36).slice(2, 7);
    let value = multi ? new Set(defaultValue) : defaultValue;

    const wrapper = document.createElement('div');
    wrapper.className = 'filter-chip';
    wrapper.id = chipId;
    wrapper.setAttribute('role', 'button');
    wrapper.setAttribute('aria-haspopup', 'listbox');
    wrapper.setAttribute('aria-expanded', 'false');
    wrapper.innerHTML = `
        <span class="fc-label"></span>
        ${Icons.chevronDown}
        <div class="popover" role="listbox"></div>
    `;
    containerEl.appendChild(wrapper);

    const labelEl   = wrapper.querySelector('.fc-label');
    const popoverEl = wrapper.querySelector('.popover');

    function renderLabel() {
        let valText = '';
        if (multi) {
            if (value.size === 0) valText = '不限';
            else if (value.size === 1) {
                const o = options.find(x => String(x.value) === String([...value][0]));
                valText = o ? o.label : '不限';
            } else valText = `${value.size} 项`;
        } else {
            if (!value) valText = '不限';
            else {
                const o = options.find(x => String(x.value) === String(value));
                valText = o ? o.label : '不限';
            }
        }
        labelEl.textContent = `${label}: ${valText}`;
        wrapper.classList.toggle('has-value', multi ? value.size > 0 : !!value);
    }

    function renderItems() {
        popoverEl.innerHTML = options.map(o => {
            const checked = multi ? value.has(o.value) : String(value) === String(o.value);
            return `<button class="popover-item${checked ? ' active' : ''}" role="option" aria-selected="${checked}" data-value="${escapeHtml(o.value)}">${escapeHtml(o.label)}</button>`;
        }).join('');
    }

    on(wrapper, 'click', (e) => {
        if (e.target.closest('.popover')) return;
        const willOpen = !wrapper.classList.contains('open');
        $$('.filter-chip.open').forEach(c => c !== wrapper && c.classList.remove('open'));
        wrapper.classList.toggle('open', willOpen);
        wrapper.setAttribute('aria-expanded', String(willOpen));
    });

    on(popoverEl, 'click', (e) => {
        const btn = e.target.closest('.popover-item');
        if (!btn) return;
        const v = btn.getAttribute('data-value');
        if (multi) {
            if (value.has(v)) value.delete(v); else value.add(v);
        } else {
            value = (value === v ? '' : v);
            wrapper.classList.remove('open');
            wrapper.setAttribute('aria-expanded', 'false');
        }
        renderItems();
        renderLabel();
        if (typeof onChange === 'function') onChange(multi ? [...value] : value);
    });

    on(document, 'click', (e) => {
        if (wrapper.contains(e.target)) return;
        if (!wrapper.classList.contains('open')) return;
        wrapper.classList.remove('open');
        wrapper.setAttribute('aria-expanded', 'false');
    });

    on(document, 'keydown', (e) => {
        if (e.key === 'Escape' && wrapper.classList.contains('open')) {
            wrapper.classList.remove('open');
            wrapper.setAttribute('aria-expanded', 'false');
        }
    });

    renderItems();
    renderLabel();

    return {
        el: wrapper,
        getValue() { return multi ? [...value] : value; },
        setValue(v) {
            value = multi ? new Set(v || []) : (v || '');
            renderItems();
            renderLabel();
        },
        clear() {
            value = multi ? new Set() : '';
            renderItems();
            renderLabel();
        },
    };
}
