// components/rangeSwitch.js —— 时间范围切换 (24h / 7d / 30d)
// 复用 .seg / .seg-item 样式

import { $$, on } from '../utils/dom.js';

const DEFAULT_RANGES = [
    { value: '24h', label: '24h' },
    { value: '7d',  label: '7 天' },
    { value: '30d', label: '30 天' },
];

let _cache = new WeakMap();

/**
 * 在指定容器内挂载分段控件
 * @returns {{ getValue, setValue, destroy }}
 */
export function createRangeSwitch(container, opts = {}) {
    const ranges = opts.ranges || DEFAULT_RANGES;
    const onChange = opts.onChange;
    let value = opts.defaultValue || ranges[0].value;

    container.classList.add('seg');
    container.innerHTML = ranges.map(r => `
        <button class="seg-item${r.value === value ? ' active' : ''}" data-value="${r.value}">${r.label}</button>
    `).join('');

    const handler = (e) => {
        const btn = e.target.closest('.seg-item');
        if (!btn) return;
        const v = btn.getAttribute('data-value');
        if (v === value) return;
        value = v;
        $$('.seg-item', container).forEach(el => el.classList.toggle('active', el === btn));
        if (typeof onChange === 'function') onChange(value);
    };
    on(container, 'click', handler);

    const ctrl = {
        getValue: () => value,
        setValue: (v) => {
            if (v === value) return;
            value = v;
            $$('.seg-item', container).forEach(el => el.classList.toggle('active', el.getAttribute('data-value') === v));
        },
        destroy: () => {
            container.removeEventListener('click', handler);
            container.innerHTML = '';
        },
    };
    _cache.set(container, ctrl);
    return ctrl;
}

export function getRangeSwitch(container) {
    return _cache.get(container);
}
