// pages/monitor/configForm.js —— 监控配置卡 (启用 / 策略 segment / 阈值滑块)
import { $, $$, on } from '../../utils/dom.js';
import { Icons } from '../../components/icons.js';
import { state } from '../../store/state.js';
import { markLoading, markSynced, markError } from '../../components/syncStatus.js';
import { toastSuccess, toastError } from '../../components/toast.js';
import * as Monitor from '../../api/monitor.js';

const STRATEGIES = [
    { value: 'notify',    label: '仅通知',     desc: '发现重复时只发 Telegram 通知, 不做处理' },
    { value: 'merge',     label: '自动合并',   desc: '同作品自动合入同组' },
    { value: 'keep_best', label: '自动留最佳', desc: '保留评分高的版本, 其余进待清理' },
    { value: 'pending',   label: '加入待确认', desc: '不直接处理, 进入待确认队列' },
];

let _initialCfg = null;

export function renderConfigForm(containerSelector) {
    const root = $(containerSelector);
    if (!root) return;
    root.classList.add('monitor-config-form');
    root.innerHTML = `
        <div class="dedup-card">
            <div class="dedup-card-header">
                <div class="dedup-card-title">${Icons.gear} <span>监控配置</span></div>
                <div class="dedup-card-actions">
                    <span class="mc-dirty" id="mc-dirty" hidden>有未保存改动</span>
                </div>
            </div>
            <div class="dedup-card-body">
                <div class="mc-row">
                    <label class="form-check"><input type="checkbox" id="mc-enabled"> <span>启用入库重复检测</span></label>
                </div>
                <div class="form-field" style="margin-top:14px">
                    <label class="form-label">自动处理策略</label>
                    <div class="seg" id="mc-strategy">
                        ${STRATEGIES.map((s, i) => `
                            <button class="seg-item${i === 0 ? ' active' : ''}" data-value="${s.value}" title="${s.desc}">${s.label}</button>
                        `).join('')}
                    </div>
                    <span class="form-hint" id="mc-strategy-desc">${STRATEGIES[0].desc}</span>
                </div>
                <div class="form-field" style="margin-top:14px">
                    <label class="form-label">评分差阈值 <span style="color:var(--accent);font-weight:600" id="mc-th-text">8</span> / 10</label>
                    <input type="range" class="form-range" id="mc-threshold" min="0" max="10" step="0.5" value="8">
                    <span class="form-hint">新文件评分高出旧版超过该阈值时, 才视为"更优". 阈值越高越严格</span>
                </div>
                <div class="mc-actions">
                    <button class="btn btn-ghost btn-sm" id="mc-reset" type="button">还原</button>
                    <button class="btn btn-primary btn-sm" id="mc-save" type="button" disabled>保存配置</button>
                </div>
            </div>
        </div>
    `;
    bindEvents(root);
}

function strategyDesc(value) {
    const s = STRATEGIES.find(x => x.value === value);
    return s ? s.desc : '';
}

function readForm() {
    return {
        enabled: $('#mc-enabled').checked,
        strategy: ($$('#mc-strategy .seg-item.active')[0] || {}).dataset?.value || 'notify',
        score_threshold: parseFloat($('#mc-threshold').value || '0') / 10,
    };
}

function setDirty(dirty) {
    const tag = $('#mc-dirty');
    const save = $('#mc-save');
    if (tag) tag.hidden = !dirty;
    if (save) save.disabled = !dirty;
}

function isEqualCfg(a, b) {
    if (!a || !b) return false;
    return a.enabled === b.enabled
        && a.strategy === b.strategy
        && Math.abs((a.score_threshold || 0) - (b.score_threshold || 0)) < 1e-6;
}

function applyToForm(cfg) {
    if (!cfg) return;
    $('#mc-enabled').checked = !!cfg.enabled;
    const tenths = Math.round((cfg.score_threshold || 0) * 10 * 10) / 10;
    $('#mc-threshold').value = String(tenths);
    $('#mc-th-text').textContent = String(tenths);
    $('#mc-threshold').style.setProperty('--range-pct', (tenths / 10 * 100) + '%');
    $$('#mc-strategy .seg-item').forEach(b => {
        b.classList.toggle('active', b.dataset.value === (cfg.strategy || 'notify'));
    });
    const desc = $('#mc-strategy-desc');
    if (desc) desc.textContent = strategyDesc(cfg.strategy || 'notify');
}

function bindEvents(root) {
    on($('#mc-strategy'), 'click', (e) => {
        const btn = e.target.closest('.seg-item');
        if (!btn) return;
        $$('#mc-strategy .seg-item').forEach(b => b.classList.toggle('active', b === btn));
        const desc = $('#mc-strategy-desc');
        if (desc) desc.textContent = strategyDesc(btn.dataset.value);
        recomputeDirty();
    });
    on($('#mc-enabled'), 'change', recomputeDirty);
    on($('#mc-threshold'), 'input', () => {
        const v = $('#mc-threshold').value;
        $('#mc-th-text').textContent = v;
        $('#mc-threshold').style.setProperty('--range-pct', (parseFloat(v) / 10 * 100) + '%');
        recomputeDirty();
    });
    on($('#mc-reset'), 'click', () => {
        applyToForm(_initialCfg);
        setDirty(false);
    });
    on($('#mc-save'), 'click', save);
}

function recomputeDirty() {
    setDirty(!isEqualCfg(readForm(), _initialCfg));
}

export async function reload() {
    markLoading();
    try {
        const cfg = await Monitor.getConfig();
        markSynced();
        _initialCfg = { ...cfg };
        state.monitor.config = cfg;
        applyToForm(cfg);
        setDirty(false);
        return cfg;
    } catch (err) {
        markError(err.code);
        toastError(`加载监控配置失败: ${err.message}`);
        return null;
    }
}

async function save() {
    const cfg = readForm();
    markLoading();
    try {
        const res = await Monitor.updateConfig(cfg);
        markSynced();
        _initialCfg = { enabled: res.enabled, strategy: res.strategy, score_threshold: res.score_threshold };
        state.monitor.config = _initialCfg;
        setDirty(false);
        toastSuccess('监控配置已保存');
        document.dispatchEvent(new CustomEvent('dedup:monitor-config-changed', { detail: _initialCfg }));
    } catch (err) {
        markError(err.code);
        toastError(`保存失败: ${err.message}`);
    }
}
