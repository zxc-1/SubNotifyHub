// 任务页（Mission Control）
// 结构：Hero LIVE + Insights row + 数据表
import { $, $$, on } from '../utils/dom.js';
import { state } from '../store/state.js';
import * as Tasks from '../api/tasks.js';
import * as Meta from '../api/meta.js';
import { renderCounts } from '../components/heroStatus.js';
import {
    refreshDashboard,
    refreshDbStock,
    renderChartView,
    renderHealthSummary,
    updateStackSub,
} from './tasks/dashboard.js';
import { createTaskModalController } from './tasks/modal.js';
import { createTaskTableController } from './tasks/table.js';

let tableController = null;

const modalController = createTaskModalController({
    renderTable: () => tableController?.renderTable(),
    renderHealthSummary,
});

tableController = createTaskTableController({
    openTaskModal: (task) => modalController.openTaskModal(task),
    renderHealthSummary,
});

// ---------------- 入口 ----------------
export async function init() {
    const [tasks, meta] = await Promise.all([Tasks.list(), Meta.getMeta()]);
    state.tasks = tasks;
    state.meta = meta || { sources: [], sections_by_source: {} };
    bindEvents();
    await refreshDashboard();
    await refreshDbStock();
    tableController.renderTable();
    renderCounts(state.tasks);
}

export async function onActivate() {
    await refreshDashboard();
    renderCounts(state.tasks);
}

function bindEvents() {
    tableController.bindEvents();
    modalController.bindEvents();

    on($('#btnNewTask'), 'click', () => modalController.openTaskModal(null));

    // Range 切换（天/周/月）—— 影响 hero rhythm + dashboard
    on($('#taskRange'), 'click', async (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn) return;
        $$('#taskRange .range-btn').forEach((item) => item.classList.toggle('active', item === btn));
        state.dash.range = btn.dataset.range;
        await refreshDashboard();
    });

    // View 切换（按板块/按来源）
    on($('#sourceView'), 'click', (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn) return;
        $$('#sourceView .range-btn').forEach((item) => item.classList.toggle('active', item === btn));
        state.dash.view = btn.dataset.view;
        renderChartView();
        updateStackSub();
    });

    // 数据库板块库存：来源切换
    on($('#dbSourceSwitch'), 'click', async (e) => {
        const btn = e.target.closest('.range-btn');
        if (!btn) return;
        $$('#dbSourceSwitch .range-btn').forEach((item) => item.classList.toggle('active', item === btn));
        state.dash.dbSource = btn.dataset.source;
        await refreshDbStock();
    });
}
