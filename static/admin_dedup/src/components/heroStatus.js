// components/heroStatus.js —— 媒体管理 Hero (LIVE + 4 KPI + 主 CTA)
// 数据从 store/state.js 读取, 接受外部 update() 调用刷新
import { $ } from '../utils/dom.js';
import { state } from '../store/state.js';
import { bytes, num, relativeTime } from '../utils/format.js';

const TARGETS = [
    { id: '115',  label: '115 网盘' },
    { id: 'emby', label: 'Emby 媒体库' },
    { id: 'all',  label: '全部 (115 + Emby)' },
];

let _onStartScan = null;

export function initHeroStatus({ onStartScan } = {}) {
    _onStartScan = onStartScan;
    renderTargets();
    bindCta();
    update();
}

function renderTargets() {
    const popover = $('#heroCtaPopover');
    if (!popover) return;
    popover.innerHTML = TARGETS.map(t => `
        <button class="hero-cta-target-row" data-target="${t.id}">
            <span class="hero-cta-target-label">${t.label}</span>
        </button>
    `).join('');
}

function bindCta() {
    const cta = $('#heroCta');
    if (!cta) return;
    const split = $('#heroCtaSplit');
    const main  = $('#heroCtaMain');
    const popover = $('#heroCtaPopover');

    if (split) split.addEventListener('click', (e) => {
        e.stopPropagation();
        cta.classList.toggle('open');
    });
    if (main) main.addEventListener('click', () => {
        const target = state.scan.target || '115';
        triggerStart(target);
    });
    if (popover) popover.addEventListener('click', (e) => {
        const row = e.target.closest('[data-target]');
        if (!row) return;
        const target = row.getAttribute('data-target');
        cta.classList.remove('open');
        triggerStart(target);
    });
    document.addEventListener('click', (e) => {
        if (cta.contains(e.target)) return;
        cta.classList.remove('open');
    });
}

function triggerStart(target) {
    state.scan.target = target;
    update();
    if (typeof _onStartScan === 'function') _onStartScan(target);
}

export function update() {
    const v = (id) => $('#' + id);
    const k = state.kpi;
    const groupsEl = v('kpiGroups');
    const filesEl  = v('kpiFiles');
    const sizeEl   = v('kpiSize');
    const lastEl   = v('kpiLast');
    if (groupsEl) groupsEl.textContent = num(k.groups);
    if (filesEl)  filesEl.textContent  = num(k.files);
    if (sizeEl)   sizeEl.textContent   = bytes(k.releasable);
    if (lastEl)   lastEl.textContent   = k.lastScanAt ? relativeTime(k.lastScanAt) : '--';

    const ctaText = v('heroCtaMainLabel');
    if (ctaText) {
        const t = TARGETS.find(x => x.id === state.scan.target);
        ctaText.textContent = `开始扫描 · ${t ? t.label : '全部'}`;
    }
    const live = v('heroLive');
    if (live) {
        const running = state.scan.status === 'running' || state.scan.status === 'queued';
        live.style.display = running ? '' : 'none';
    }
}
