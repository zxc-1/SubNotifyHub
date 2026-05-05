// components/cronInput.js —— Cron 输入框 + 实时下次触发预览 + 预设下拉
import { $, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { describeNext, CRON_PRESETS } from '../utils/cron.js';
import { debounce } from '../utils/debounce.js';

/**
 * 在容器内挂载 cron 输入组件
 * @param {HTMLElement} container
 * @param {Object} opts { value: '0 3 * * *', onChange?: (value, valid) => void, label?: string, hint?: string }
 * @returns {{ getValue, setValue, isValid, destroy }}
 */
export function createCronInput(container, opts = {}) {
    const id = 'cron-' + Math.random().toString(36).slice(2, 8);
    let value = opts.value || '0 3 * * *';
    let valid = true;

    container.innerHTML = `
        <div class="form-field cron-input">
            ${opts.label ? `<label class="form-label">${escapeHtml(opts.label)}</label>` : ''}
            <div class="cron-row">
                <input type="text" class="form-input code" id="${id}-input" placeholder="例: 0 3 * * *" autocomplete="off" spellcheck="false" />
                <select class="form-select" id="${id}-preset" title="预设">
                    <option value="">预设…</option>
                    ${CRON_PRESETS.map(p => `<option value="${escapeHtml(p.value)}">${escapeHtml(p.label)}</option>`).join('')}
                </select>
            </div>
            <span class="form-hint" id="${id}-hint">${opts.hint || '5 字段: 分 时 日 月 周'}</span>
            <span class="cron-next" id="${id}-next"></span>
        </div>`;

    const inputEl = $(`#${id}-input`, container);
    const presetEl = $(`#${id}-preset`, container);
    const hintEl = $(`#${id}-hint`, container);
    const nextEl = $(`#${id}-next`, container);

    inputEl.value = value;
    refresh();

    function syncFromInput() {
        value = inputEl.value.trim();
        refresh();
    }

    const handle = debounce(() => {
        syncFromInput();
        if (typeof opts.onChange === 'function') opts.onChange(value, valid);
    }, 200);

    on(inputEl, 'input', handle);
    on(presetEl, 'change', () => {
        const v = presetEl.value;
        presetEl.value = '';
        if (!v) return;
        inputEl.value = v;
        value = v;
        refresh();
        if (typeof opts.onChange === 'function') opts.onChange(value, valid);
    });

    function refresh() {
        const expr = (inputEl.value || '').trim();
        if (!expr) {
            valid = false;
            nextEl.textContent = '';
            nextEl.classList.remove('valid', 'invalid');
            hintEl.textContent = opts.hint || '5 字段: 分 时 日 月 周';
            hintEl.classList.remove('error');
            return;
        }
        const result = describeNext(expr);
        if (result.ok) {
            valid = true;
            nextEl.textContent = `下次触发: ${result.label}`;
            nextEl.classList.add('valid');
            nextEl.classList.remove('invalid');
            hintEl.textContent = opts.hint || '5 字段: 分 时 日 月 周';
            hintEl.classList.remove('error');
        } else {
            valid = false;
            nextEl.textContent = '';
            nextEl.classList.remove('valid');
            hintEl.textContent = `无效 cron: ${result.error}`;
            hintEl.classList.add('error');
        }
    }

    return {
        getValue: () => { syncFromInput(); return value; },
        isValid: () => { syncFromInput(); return valid; },
        setValue: (v) => {
            value = v || '';
            inputEl.value = value;
            refresh();
        },
        destroy: () => { container.innerHTML = ''; },
    };
}
