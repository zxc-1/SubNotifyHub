// 任务页（Mission Control）
// 结构：Hero LIVE + Insights row + 数据表
import { $, $$, on } from '../utils/dom.js';
import { escapeHtml } from '../utils/escape.js';
import { fmtTime, fmtFreq, nextRunStr } from '../utils/format.js';
import { state } from '../store/state.js';
import * as Tasks    from '../api/tasks.js';
import * as TaskDash from '../api/taskDash.js';
import * as Stats    from '../api/stats.js';
import { toast } from '../components/toast.js';
import { openModal, closeModal } from '../components/modal.js';
import { renderHorizontalBars } from '../charts/horizontalBars.js';
import { renderAreaChart }      from '../charts/areaChart.js';
import { renderCounts, renderRhythm, startNowRunningSim, stopNowRunningSim } from '../components/heroStatus.js';
import { Icons } from '../components/icons.js';

// —— 任务表本地状态
const tableState = {
    search: '',
    filterStatus: '',  // '' | enabled | failed | paused
    selected: new Set(),
    focusIdx: -1,
};

// —— 来自 mock 的 nowTargets
let nowTargets = [];

// ---------------- 入口 ----------------
export async function init() {
    state.tasks = await Tasks.list();
    bindEvents();
    await refreshDashboard();
    await refreshDbStock();
    renderTable();
    renderCounts(state.tasks);

    // 启动"现在抓取"模拟
    try {
        const dashMod = await import('../../mock/taskDash.js');
        nowTargets = dashMod.getNowTargets ? dashMod.getNowTargets() : [];
    } catch (err) {
        console.warn('[tasks] nowTargets mock 加载失败，跳过现在抓取模拟：', err);
    }
    startNowRunningSim(nowTargets);
}

export async function onActivate() {
    await refreshDashboard();
    renderCounts(state.tasks);
}

// ---------------- Dashboard ----------------
async function refreshDashboard() {
    const data = await TaskDash.getDash(state.dash.range);
    state.dash.data = data;
    renderRhythm(data.rhythm, state.dash.range);
    renderChartView();
    updateStackSub();
    renderHealthSummary();
}

function renderChartView() {
    const isSections = state.dash.view === 'sections';
    const sb = $('#sectionBars');
    const ac = $('#areaChart');
    const lg = $('#stackLegend');
    if (sb) sb.style.display = isSections ? '' : 'none';
    if (ac) ac.style.display = isSections ? 'none' : '';
    if (lg) lg.style.display = isSections ? 'none' : '';
    if (isSections) {
        renderHorizontalBars('#sectionBars', state.dash.data.sections);
    } else {
        renderAreaChart('#areaChart', state.dash.data.daily, state.dash.range);
    }
}

function updateStackSub() {
    const sub = $('#stackSub');
    if (!sub) return;
    const rangeLbl = { day: '近 14 天', week: '近 8 周', month: '近 6 月' }[state.dash.range];
    sub.textContent = state.dash.view === 'sections'
        ? `${rangeLbl} sehuatang 各板块累计贡献`
        : `${rangeLbl}各来源堆叠贡献`;
}

// ---------------- Insights aside: 健康分布 mini donut ----------------
function renderHealthSummary() {
    const tasks = state.tasks || [];
    const ok    = tasks.filter(t => t.enabled && t.lastOk).length;
    const warn  = 0;  // 留作未来扩展（如延迟告警）
    const err   = tasks.filter(t => t.enabled && !t.lastOk).length;
    const idle  = tasks.filter(t => !t.enabled).length;
    const total = tasks.length || 1;

    const segments = [
        { value: ok,   color: '#22c55e' },
        { value: warn, color: '#f59e0b' },
        { value: err,  color: '#ef4444' },
        { value: idle, color: 'rgba(255,255,255,0.18)' },
    ].filter(s => s.value > 0);

    const cx = 39, cy = 39, R = 28, W = 8;
    let cum = 0;
    const segs = segments.map(s => {
        const deg = (s.value / total) * 360;
        const path = arcPath(cx, cy, R, cum, cum + Math.max(0.5, deg - 0.6));
        cum += deg;
        return `<path d="${path}" stroke="${s.color}" stroke-width="${W}" fill="none"/>`;
    }).join('');

    $('#healthSummary').innerHTML = `
        <div class="health-mini-donut">
            <svg viewBox="0 0 78 78" role="img" aria-label="任务健康分布">
                <circle cx="${cx}" cy="${cy}" r="${R}" stroke="rgba(255,255,255,0.05)" stroke-width="${W}" fill="none"/>
                ${segs}
            </svg>
            <div class="health-mini-center">
                <div class="num">${ok}/${tasks.length}</div>
                <div class="lbl">健康</div>
            </div>
        </div>
        <div class="health-counts">
            <div class="hc-item ok"><b>${ok}</b> 健康</div>
            <div class="hc-item err"><b>${err}</b> 失败</div>
            <div class="hc-item idle"><b>${idle}</b> 未启用</div>
            <div class="hc-item warn"><b>${warn}</b> 告警</div>
        </div>
    `;
}

function polar(cx, cy, r, deg) {
    const a = (deg - 90) * Math.PI / 180;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}
function arcPath(cx, cy, r, startDeg, endDeg) {
    const [sx, sy] = polar(cx, cy, r, startDeg);
    const [ex, ey] = polar(cx, cy, r, endDeg);
    const large = endDeg - startDeg > 180 ? 1 : 0;
    return `M${sx.toFixed(2)} ${sy.toFixed(2)} A${r} ${r} 0 ${large} 1 ${ex.toFixed(2)} ${ey.toFixed(2)}`;
}

// ---------------- 数据库板块库存（mini bars 替代 donut） ----------------
const DB_TITLES = {
    sht:    'sehuatang 全量',
    t66y:   't66y 全量',
    x1080x: 'x1080x 全量',
    all:    '所有来源',
};

async function refreshDbStock() {
    const data = await Stats.getSectionStock(state.dash.dbSource);
    const max = Math.max(1, ...data.map(d => d.value));
    const total = data.reduce((a, d) => a + d.value, 0);
    const html = data.map(s => {
        const pct = total > 0 ? Math.round(s.value / total * 100) : 0;
        const w = Math.round((s.value / max) * 100);
        return `
            <div class="dsm-row" title="${escapeHtml(s.name)}: ${s.value.toLocaleString()} (${pct}%)">
                <span class="dsm-name">${escapeHtml(s.name)}</span>
                <span class="dsm-track"><span class="dsm-fill" style="width:${w}%;background:${s.color}"></span></span>
                <span class="dsm-val">${s.value.toLocaleString()}<small>${pct}%</small></span>
            </div>
        `;
    }).join('');
    $('#dbStockMini').innerHTML = html;
}

// ---------------- 任务数据表 ----------------
function getFilteredTasks() {
    const q = tableState.search.trim().toLowerCase();
    let list = state.tasks || [];
    if (tableState.filterStatus) {
        list = list.filter(t => {
            if (tableState.filterStatus === 'paused')  return !t.enabled;
            if (tableState.filterStatus === 'failed')  return t.enabled && !t.lastOk;
            if (tableState.filterStatus === 'enabled') return t.enabled && t.lastOk;
            return true;
        });
    }
    if (q) {
        list = list.filter(t => {
            const hay = [
                t.name,
                ...(t.sources || []),
                ...(t.sections || []),
                ...(t.keywords || []),
            ].join(' ').toLowerCase();
            return hay.includes(q);
        });
    }
    return list;
}

function renderTable() {
    const list = getFilteredTasks();
    const empty = $('#taskEmpty');
    const body  = $('#tasksTableBody');

    if (!list.length) {
        body.innerHTML = '';
        empty.style.display = '';
        renderBulkBar();
        return;
    }
    empty.style.display = 'none';
    body.innerHTML = list.map(renderRow).join('');
    renderBulkBar();
}

function mergeRunResult(res) {
    if (!res || !res.task || !res.task.id) return;
    const t = state.tasks.find(x => x.id === res.task.id);
    if (t) Object.assign(t, res.task);
}

function renderRow(t) {
    const isIdle  = !t.enabled;
    const isErr   = t.enabled && !t.lastOk;
    const statusKey = isIdle ? 'idle' : isErr ? 'err' : 'on';
    const statusText = isIdle ? '暂停' : isErr ? '失败' : '运行';

    // 7 天 sparkline 数据
    const spark = t.spark || [];
    const max = Math.max(1, ...spark);
    const sparkCls = isIdle ? 'idle' : (spark.reduce((a, b) => a + b, 0) === 0 ? 'bad' : (spark[spark.length - 1] >= spark[0] ? 'good' : 'warn'));
    const sparkHtml = spark.map((v, i) => {
        const h = Math.max(2, Math.round((v / max) * 100));
        const last = i === spark.length - 1 ? ' last' : '';
        return `<span class="bar${last}" style="height:${h}%"></span>`;
    }).join('');

    // 健康分（粗略：lastOk + 任务有近期产出 → 100；失败 → 0；闲置 → idle）
    const healthScore = isIdle ? null : (t.lastOk ? Math.min(100, 80 + (t.lastCount || 0) * 1) : 0);
    const healthCls = healthScore == null ? 'idle' : healthScore >= 85 ? 'good' : healthScore >= 50 ? 'warn' : 'bad';
    const healthDisplay = healthScore == null ? '—' : `${healthScore}`;

    // 频率
    const freqText = fmtFreq(t.freq);

    // 下次 / 上次
    const nextLabel = isIdle ? '未启用' : (t.freq === 'manual' ? '仅手动' : nextRunStr(t.freq));
    const lastLabel = t.lastRun ? fmtTime(t.lastRun) : '从未';

    // 关键词内联展示（最多 3 个）
    const kwHtml = (t.keywords || []).slice(0, 3).map(k => `<span class="kw">#${escapeHtml(k)}</span>`).join('') +
        ((t.keywords || []).length > 3 ? `<span class="kw">+${t.keywords.length - 3}</span>` : '');

    const checked = tableState.selected.has(t.id) ? 'checked' : '';
    const selectedCls = tableState.selected.has(t.id) ? ' is-selected' : '';

    return `
        <div class="tasks-tr tasks-row${selectedCls}" role="row" data-id="${t.id}" tabindex="0">
            <div class="tasks-td col-check" role="cell">
                <input type="checkbox" data-act="select" data-id="${t.id}" ${checked} aria-label="选择 ${escapeHtml(t.name)}">
            </div>
            <div class="tasks-td col-status" role="cell">
                <span class="row-status-dot ${statusKey}" aria-hidden="true"></span>
                <span class="row-status-text ${statusKey}">${statusText}</span>
            </div>
            <div class="tasks-td col-name" role="cell">
                <span class="row-name-text">${escapeHtml(t.name)}</span>
                <span class="row-keywords">${kwHtml || '<span class="kw" style="color:var(--faint);opacity:0.5">—</span>'}</span>
            </div>
            <div class="tasks-td col-source" role="cell">
                <span class="row-sources">${(t.sources || []).map(escapeHtml).join(' · ') || '—'}</span>
                <span class="row-sections">${(t.sections || []).map(escapeHtml).join(' / ') || '—'}</span>
            </div>
            <div class="tasks-td col-spark" role="cell">
                <div class="row-spark ${sparkCls}" aria-label="近 7 天趋势">${sparkHtml}</div>
            </div>
            <div class="tasks-td col-health col-num ${healthCls}" role="cell">${healthDisplay}</div>
            <div class="tasks-td col-freq" role="cell">${freqText}</div>
            <div class="tasks-td col-next" role="cell">
                <span class="row-next-line ${isIdle ? 'idle' : ''}">${nextLabel}</span>
                <span class="row-last-line">上次：${lastLabel}</span>
            </div>
            <div class="tasks-td col-actions" role="cell">
                <label class="switch" title="${t.enabled ? '启用中' : '已暂停'}">
                    <input type="checkbox" data-act="toggle" data-id="${t.id}" ${t.enabled ? 'checked' : ''}>
                    <span class="switch-slider"></span>
                </label>
                <button class="row-action run" data-act="run" data-id="${t.id}" title="立即运行" aria-label="立即运行">
                    <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                </button>
                <button class="row-action" data-act="edit" data-id="${t.id}" title="编辑" aria-label="编辑">
                    <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
                </button>
            </div>
        </div>
    `;
}

function renderBulkBar() {
    const bar = $('#bulkBar');
    if (!bar) return;
    const n = tableState.selected.size;
    bar.hidden = n === 0;
    if (n > 0) $('#bulkCount').textContent = n;
}

// ---------------- 事件 ----------------
function bindEvents() {
    // 表格点击
    on($('#tasksTableBody'), 'click', async (e) => {
        const cb = e.target.closest('input[data-act="select"]');
        if (cb) {
            const id = cb.dataset.id;
            if (cb.checked) tableState.selected.add(id);
            else tableState.selected.delete(id);
            const row = cb.closest('.tasks-row');
            if (row) row.classList.toggle('is-selected', cb.checked);
            renderBulkBar();
            return;
        }
        const toggle = e.target.closest('input[data-act="toggle"]');
        if (toggle) {
            const id = toggle.dataset.id;
            await Tasks.toggle(id, toggle.checked);
            const t = state.tasks.find(x => x.id === id);
            if (t) t.enabled = toggle.checked;
            renderTable();
            renderCounts(state.tasks);
            renderHealthSummary();
            return;
        }
        const btn = e.target.closest('[data-act]');
        if (!btn) return;
        const id = btn.dataset.id;
        const t = state.tasks.find(x => x.id === id);
        if (!t) return;
        if (btn.dataset.act === 'edit') {
            openTaskModal(t);
        } else if (btn.dataset.act === 'run') {
            toast(`▶ 任务「${t.name}」已开始执行`, 'info');
            try {
                const res = await Tasks.run(id);
                mergeRunResult(res);
                renderTable();
                renderCounts(state.tasks);
                renderHealthSummary();
                toast(`完成，抓到 ${res.got} 条`, 'success');
            } catch (err) {
                toast(`运行失败：${err.message}`, 'error');
            }
        }
    });

    // 行点击（除 input/button 外）打开编辑
    on($('#tasksTableBody'), 'click', (e) => {
        if (e.target.closest('input, button, label')) return;
        const row = e.target.closest('.tasks-row');
        if (!row) return;
        const t = state.tasks.find(x => x.id === row.dataset.id);
        if (t) openTaskModal(t);
    });

    // 键盘：J/K/Enter/X/⌘D
    on($('#tasksTableBody'), 'keydown', async (e) => {
        const list = $$('#tasksTableBody .tasks-row');
        if (!list.length) return;
        const idx = list.findIndex(r => r === document.activeElement);
        if (e.key === 'j' || e.key === 'ArrowDown') {
            e.preventDefault();
            const next = list[Math.min(list.length - 1, (idx < 0 ? 0 : idx + 1))];
            next?.focus();
        } else if (e.key === 'k' || e.key === 'ArrowUp') {
            e.preventDefault();
            const prev = list[Math.max(0, idx - 1)];
            prev?.focus();
        } else if (e.key === 'Enter' && idx >= 0) {
            e.preventDefault();
            const t = state.tasks.find(x => x.id === list[idx].dataset.id);
            if (t) openTaskModal(t);
        } else if (e.key.toLowerCase() === 'x' && idx >= 0 && !e.metaKey && !e.ctrlKey) {
            e.preventDefault();
            const t = state.tasks.find(x => x.id === list[idx].dataset.id);
            if (!t) return;
            t.enabled = !t.enabled;
            await Tasks.toggle(t.id, t.enabled);
            renderTable();
            renderCounts(state.tasks);
            renderHealthSummary();
            // 保持焦点
            setTimeout(() => $$('#tasksTableBody .tasks-row')[idx]?.focus(), 0);
        } else if (e.key.toLowerCase() === 'd' && (e.metaKey || e.ctrlKey) && idx >= 0) {
            e.preventDefault();
            const t = state.tasks.find(x => x.id === list[idx].dataset.id);
            if (!t) return;
            toast(`▶ 任务「${t.name}」已开始执行`, 'info');
            try {
                const res = await Tasks.run(t.id);
                mergeRunResult(res);
                renderTable();
                renderCounts(state.tasks);
                renderHealthSummary();
                toast('运行完成', 'success');
            } catch (err) {
                toast(`运行失败：${err.message}`, 'error');
            }
        }
    });

    // 全选
    on($('#tasksSelectAll'), 'change', (e) => {
        const list = getFilteredTasks();
        if (e.target.checked) list.forEach(t => tableState.selected.add(t.id));
        else list.forEach(t => tableState.selected.delete(t.id));
        renderTable();
    });

    // 搜索
    on($('#tasksSearch'), 'input', (e) => {
        tableState.search = e.target.value;
        renderTable();
    });

    // 状态过滤 chip
    bindStatusFilterChip();

    // 批量操作
    on($('#bulkBar'), 'click', async (e) => {
        const btn = e.target.closest('[data-bulk]');
        if (!btn) return;
        const ids = Array.from(tableState.selected);
        const op = btn.dataset.bulk;
        if (op === 'clear') {
            tableState.selected.clear();
            renderTable();
            return;
        }
        if (op === 'enable' || op === 'disable') {
            const v = op === 'enable';
            for (const id of ids) {
                await Tasks.toggle(id, v);
                const t = state.tasks.find(x => x.id === id);
                if (t) t.enabled = v;
            }
            tableState.selected.clear();
            renderTable();
            renderCounts(state.tasks);
            renderHealthSummary();
            toast(`已${v ? '启用' : '暂停'} ${ids.length} 个任务`, 'success');
        } else if (op === 'run') {
            toast(`▶ 启动 ${ids.length} 个任务`, 'info');
            for (const id of ids) {
                try {
                    mergeRunResult(await Tasks.run(id));
                } catch {}
            }
            tableState.selected.clear();
            renderTable();
            renderCounts(state.tasks);
            renderHealthSummary();
            toast('批量运行完成', 'success');
        } else if (op === 'delete') {
            if (!confirm(`确认删除选中的 ${ids.length} 个任务？此操作不可撤销`)) return;
            for (const id of ids) {
                await Tasks.remove(id);
            }
            state.tasks = state.tasks.filter(x => !tableState.selected.has(x.id));
            tableState.selected.clear();
            renderTable();
            renderCounts(state.tasks);
            renderHealthSummary();
            toast('已删除', 'success');
        }
    });

    on($('#btnNewTask'), 'click', () => openTaskModal(null));

    // Range 切换（天/周/月）—— 影响 hero rhythm + dashboard
    on($('#taskRange'), 'click', async (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn) return;
        $$('#taskRange .range-btn').forEach(b => b.classList.toggle('active', b === btn));
        state.dash.range = btn.dataset.range;
        await refreshDashboard();
    });

    // View 切换（按板块/按来源）
    on($('#sourceView'), 'click', (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn) return;
        $$('#sourceView .range-btn').forEach(b => b.classList.toggle('active', b === btn));
        state.dash.view = btn.dataset.view;
        renderChartView();
        updateStackSub();
    });

    // 数据库板块库存：来源切换
    on($('#dbSourceSwitch'), 'click', async (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn) return;
        $$('#dbSourceSwitch .range-btn').forEach(b => b.classList.toggle('active', b === btn));
        state.dash.dbSource = btn.dataset.source;
        await refreshDbStock();
    });

    bindTaskModalEvents();
}

function bindStatusFilterChip() {
    const chip = $('.tasks-table-card .filter-chip[data-filter="status"]');
    if (!chip) return;
    const items = chip.querySelectorAll('.popover-item');
    items.forEach((it, idx) => {
        it.setAttribute('role', 'option');
        it.setAttribute('tabindex', '-1');
        it.dataset.idx = String(idx);
    });

    on(chip, 'click', (e) => {
        const item = e.target.closest('.popover-item');
        if (item) {
            const v = item.dataset.value;
            tableState.filterStatus = v;
            chip.querySelectorAll('.popover-item').forEach(i => {
                const on = i === item;
                i.classList.toggle('active', on);
                i.setAttribute('aria-selected', on ? 'true' : 'false');
            });
            const labelMap = { '': '状态：全部', enabled: '状态：运行中', failed: '状态：最近失败', paused: '状态：已暂停' };
            chip.querySelector('[data-label]').textContent = labelMap[v];
            chip.classList.toggle('has-value', v !== '');
            chip.classList.remove('open');
            chip.setAttribute('aria-expanded', 'false');
            renderTable();
            return;
        }
        const isOpen = chip.classList.contains('open');
        chip.classList.toggle('open', !isOpen);
        chip.setAttribute('aria-expanded', String(!isOpen));
        e.stopPropagation();
    });
    on(document, 'click', (e) => {
        if (!e.target.closest('.tasks-table-card .filter-chip')) {
            chip.classList.remove('open');
            chip.setAttribute('aria-expanded', 'false');
        }
    });
}

// ---------------- 任务编辑 modal ----------------
function openTaskModal(task) {
    state.editingTaskId   = task ? task.id : null;
    state.currentKeywords = task ? task.keywords.slice() : [];

    $('#taskModalTitle').textContent = task ? '编辑任务' : '新建任务';
    $('#taskName').value = task ? task.name : '';

    $$('#taskSources input').forEach(cb  => cb.checked = task ? task.sources.includes(cb.value) : false);
    $$('#taskSections input').forEach(cb => cb.checked = task ? task.sections.includes(cb.value) : false);
    $$('input[name="freq"]').forEach(rb  => rb.checked = (task ? task.freq : 'daily') === rb.value);

    renderKwTags();
    $('#btnDeleteTask').style.display = task ? '' : 'none';
    openModal('taskModal');
}

function renderKwTags() {
    $('#kwTags').innerHTML = state.currentKeywords.map(k => `
        <span class="kw-tag">#${escapeHtml(k)} <span class="kw-tag-x" data-kw="${escapeHtml(k)}">×</span></span>
    `).join('');
}

function bindTaskModalEvents() {
    on($('#kwInput'), 'keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            const v = e.target.value.trim();
            if (v && !state.currentKeywords.includes(v)) {
                state.currentKeywords.push(v);
                renderKwTags();
            }
            e.target.value = '';
        }
    });
    on($('#kwTags'), 'click', (e) => {
        const x = e.target.closest('[data-kw]');
        if (!x) return;
        state.currentKeywords = state.currentKeywords.filter(k => k !== x.dataset.kw);
        renderKwTags();
    });
    on($('#btnSaveTask'), 'click', async () => {
        const name = $('#taskName').value.trim();
        if (!name) { toast('请输入任务名称', 'error'); return; }
        const sources  = [...$$('#taskSources input:checked')].map(cb => cb.value);
        const sections = [...$$('#taskSections input:checked')].map(cb => cb.value);
        if (!sources.length) { toast('请至少选择一个来源', 'error'); return; }
        const freq = $('input[name="freq"]:checked').value;

        const payload = {
            id: state.editingTaskId || undefined,
            name, sources, sections,
            keywords: state.currentKeywords.slice(),
            freq,
        };
        const saved = await Tasks.upsert(payload);
        if (state.editingTaskId) {
            const t = state.tasks.find(x => x.id === state.editingTaskId);
            if (t) Object.assign(t, saved);
            toast('已更新', 'success');
        } else {
            state.tasks.push(saved);
            toast('已创建任务', 'success');
        }
        renderTable();
        renderCounts(state.tasks);
        renderHealthSummary();
        closeModal('taskModal');
    });
    on($('#btnDeleteTask'), 'click', async () => {
        if (!state.editingTaskId) return;
        if (!confirm('确认删除这个任务？')) return;
        await Tasks.remove(state.editingTaskId);
        state.tasks = state.tasks.filter(x => x.id !== state.editingTaskId);
        renderTable();
        renderCounts(state.tasks);
        renderHealthSummary();
        closeModal('taskModal');
        toast('已删除任务', 'success');
    });
}
