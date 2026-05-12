// components/heroStatus.js —— Hero KPI + range-switch 联动
import { $ } from '../utils/dom.js';
import { state } from '../store/state.js';
import { num } from '../utils/format.js';
import { createRangeSwitch } from './rangeSwitch.js';

let _rangeSwitch = null;
let _onChange = null;

const RANGE_MS = {
    '24h': 24 * 3600 * 1000,
    '7d':  7  * 24 * 3600 * 1000,
    '30d': 30 * 24 * 3600 * 1000,
};

export function initHeroStatus({ onRangeChange } = {}) {
    _onChange = onRangeChange;
    const container = $('#heroRange');
    if (container) {
        _rangeSwitch = createRangeSwitch(container, {
            ranges: [
                { value: '24h', label: '24h' },
                { value: '7d',  label: '7 天' },
                { value: '30d', label: '30 天' },
            ],
            defaultValue: state.range || '24h',
            onChange: (v) => {
                state.range = v;
                update();
                if (typeof _onChange === 'function') _onChange(v);
            },
        });
    }
    update();
}

export function update() {
    const set = (id, v) => { const el = $('#' + id); if (el) el.textContent = v; };
    set('kpiTotal',   num(state.subs.length));
    const active = state.subs.filter(s => (s.filters || {}).notify_new_items !== false).length;
    set('kpiActive',  num(active));
    let ignored = 0;
    Object.values(state.ignoreCounts || {}).forEach(v => ignored += (Number(v) || 0));
    set('kpiIgnored', num(ignored));
    set('kpiNew',     num(countNewInRange(state.range || '24h')));
    const labelEl = $('#kpiNewLabel');
    if (labelEl) labelEl.textContent = ({ '24h': '24h 新增', '7d': '7 天新增', '30d': '30 天新增' })[state.range || '24h'] || '24h 新增';
}

function countNewInRange(range) {
    const since = Date.now() - (RANGE_MS[range] || RANGE_MS['24h']);
    let total = 0;
    Object.values(state.snapshots || {}).forEach(snap => {
        const items = (snap && snap.last_items) || [];
        items.forEach(it => {
            const ts = Number(it.discovered_at || it.first_seen_ts || it.ts || 0);
            if (ts && ts * (ts < 1e12 ? 1000 : 1) >= since) total += 1;
        });
        const lastTs = Number(snap && snap.last_success_ts) || 0;
        if (!items.length && lastTs && lastTs * (lastTs < 1e12 ? 1000 : 1) >= since) {
            total += Number(snap.new_items_count || 0);
        }
    });
    return total;
}
