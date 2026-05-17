import { $, $$, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { fmtTime, fmtFreq, nextRunStr } from '../../utils/format.js';
import { state } from '../../store/state.js';
import * as Tasks from '../../api/tasks.js';
import { toast } from '../../components/toast.js';
import { renderCounts } from '../../components/heroStatus.js';

const tableState = {
    search: '',
    filterStatus: '',
    selected: new Set(),
};

export function createTaskTableController({ openTaskModal, renderHealthSummary }) {
    const renderTaskSummary = () => {
        renderCounts(state.tasks);
        renderHealthSummary();
    };

    function getFilteredTasks() {
        const query = tableState.search.trim().toLowerCase();
        let list = state.tasks || [];
        if (tableState.filterStatus) {
            list = list.filter((task) => {
                const status = String(task.healthStatus || task.runStatus || '').toLowerCase();
                if (tableState.filterStatus === 'paused') return !task.enabled;
                if (tableState.filterStatus === 'failed') return task.enabled && status === 'failed';
                if (tableState.filterStatus === 'running') return task.enabled && status === 'running';
                if (tableState.filterStatus === 'healthy') return task.enabled && ['success', 'ready'].includes(status);
                return true;
            });
        }
        if (query) {
            list = list.filter((task) => {
                const haystack = [
                    task.name,
                    ...(task.sources || []),
                    ...(task.sections || []),
                    ...(task.keywords || []),
                ].join(' ').toLowerCase();
                return haystack.includes(query);
            });
        }
        return list;
    }

    function pruneSelectionToVisible(list = getFilteredTasks()) {
        const visible = new Set(list.map((task) => task.id));
        tableState.selected = new Set([...tableState.selected].filter((id) => visible.has(id)));
    }

    function getVisibleSelectedIds() {
        const visible = new Set(getFilteredTasks().map((task) => task.id));
        return [...tableState.selected].filter((id) => visible.has(id));
    }

    function renderBulkBar() {
        const bar = $('#bulkBar');
        if (!bar) return;
        const count = getVisibleSelectedIds().length;
        bar.hidden = count === 0;
        $('#bulkCount').textContent = count;
    }

    function syncSelectAllState(list = getFilteredTasks()) {
        const checkbox = $('#tasksSelectAll');
        if (!checkbox) return;
        const visibleIds = list.map((task) => task.id);
        const selectedVisible = visibleIds.filter((id) => tableState.selected.has(id));
        checkbox.checked = visibleIds.length > 0 && selectedVisible.length === visibleIds.length;
        checkbox.indeterminate = selectedVisible.length > 0 && selectedVisible.length < visibleIds.length;
    }

    function renderRow(task) {
        const status = String(task.healthStatus || task.runStatus || '').toLowerCase();
        const isIdle = !task.enabled || status === 'idle';
        const isRunning = task.enabled && status === 'running';
        const isErr = task.enabled && status === 'failed';
        const statusKey = isIdle ? 'idle' : isErr ? 'err' : isRunning ? 'warn' : 'on';
        const statusText = isIdle ? '暂停' : isErr ? '失败' : isRunning ? '运行中' : '运行';

        const spark = task.spark || [];
        const max = Math.max(1, ...spark);
        const sparkClass = isIdle
            ? 'idle'
            : (spark.reduce((sum, item) => sum + item, 0) === 0 ? 'bad' : (spark[spark.length - 1] >= spark[0] ? 'good' : 'warn'));
        const sparkHtml = spark.map((value, index) => {
            const height = Math.max(2, Math.round((value / max) * 100));
            const lastClass = index === spark.length - 1 ? ' last' : '';
            return `<span class="bar${lastClass}" style="height:${height}%"></span>`;
        }).join('');

        const healthScore = isIdle ? null : isRunning ? 60 : (task.lastOk ? Math.min(100, 80 + (task.lastCount || 0) * 1) : 0);
        const healthClass = healthScore == null ? 'idle' : healthScore >= 85 ? 'good' : healthScore >= 50 ? 'warn' : 'bad';
        const healthDisplay = healthScore == null ? '—' : `${healthScore}`;

        const nextLabel = isIdle ? '未启用' : (task.freq === 'manual' ? '仅手动' : nextRunStr(task.freq));
        const lastLabel = task.lastRun ? fmtTime(task.lastRun) : '从未';
        const keywords = Array.isArray(task.keywords) ? task.keywords.filter(Boolean) : [];
        const keywordsHtml = keywords.length
            ? keywords.map((keyword) => `<span class="kw">#${escapeHtml(keyword)}</span>`).join('')
            : '<span class="kw" style="color:var(--faint);opacity:0.5">按来源与板块抓取</span>';

        const checked = tableState.selected.has(task.id) ? 'checked' : '';
        const selectedClass = tableState.selected.has(task.id) ? ' is-selected' : '';

        return `
            <div class="tasks-tr tasks-row${selectedClass}" role="row" data-id="${task.id}" tabindex="0">
                <div class="tasks-td col-check" role="cell">
                    <input type="checkbox" data-act="select" data-id="${task.id}" ${checked} aria-label="选择 ${escapeHtml(task.name)}">
                </div>
                <div class="tasks-td col-status" role="cell">
                    <span class="row-status-dot ${statusKey}" aria-hidden="true"></span>
                    <span class="row-status-text ${statusKey}">${statusText}</span>
                </div>
                <div class="tasks-td col-name" role="cell">
                    <span class="row-name-text">${escapeHtml(task.name)}</span>
                    <span class="row-keywords">${keywordsHtml}</span>
                </div>
                <div class="tasks-td col-source" role="cell">
                    <span class="row-sources">${(task.sources || []).map(escapeHtml).join(' · ') || '—'}</span>
                    <span class="row-sections">${(task.sections || []).map(escapeHtml).join(' / ') || '—'}</span>
                </div>
                <div class="tasks-td col-spark" role="cell">
                    <div class="row-spark ${sparkClass}" aria-label="近 7 天趋势">${sparkHtml}</div>
                </div>
                <div class="tasks-td col-health col-num ${healthClass}" role="cell">${healthDisplay}</div>
                <div class="tasks-td col-freq" role="cell">${fmtFreq(task.freq)}</div>
                <div class="tasks-td col-next" role="cell">
                    <span class="row-next-line ${isIdle ? 'idle' : ''}">${nextLabel}</span>
                    <span class="row-last-line">上次：${lastLabel}</span>
                </div>
                <div class="tasks-td col-actions" role="cell">
                    <label class="switch" title="${task.enabled ? '启用中' : '已暂停'}">
                        <input type="checkbox" data-act="toggle" data-id="${task.id}" ${task.enabled ? 'checked' : ''}>
                        <span class="switch-slider"></span>
                    </label>
                    <button class="row-action run" data-act="run" data-id="${task.id}" title="立即运行" aria-label="立即运行">
                        <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                    </button>
                    <button class="row-action" data-act="edit" data-id="${task.id}" title="编辑" aria-label="编辑">
                        <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
                    </button>
                </div>
            </div>
        `;
    }

    function renderTable() {
        const list = getFilteredTasks();
        const empty = $('#taskEmpty');
        const body = $('#tasksTableBody');
        if (!empty || !body) return;

        pruneSelectionToVisible(list);
        if (!list.length) {
            body.innerHTML = '';
            empty.style.display = '';
            renderBulkBar();
            syncSelectAllState(list);
            return;
        }
        empty.style.display = 'none';
        body.innerHTML = list.map(renderRow).join('');
        renderBulkBar();
        syncSelectAllState(list);
    }

    function mergeRunResult(res) {
        if (!res || !res.task || !res.task.id) return;
        const task = state.tasks.find((item) => item.id === res.task.id);
        if (task) Object.assign(task, res.task);
    }

    function bindStatusFilterChip() {
        const chip = $('.tasks-table-card .filter-chip[data-filter="status"]');
        if (!chip) return;
        const items = chip.querySelectorAll('.popover-item');
        items.forEach((item, index) => {
            item.setAttribute('role', 'option');
            item.setAttribute('tabindex', '-1');
            item.dataset.idx = String(index);
        });

        on(chip, 'click', (e) => {
            const item = e.target.closest('.popover-item');
            if (item) {
                const value = item.dataset.value;
                tableState.filterStatus = value;
                chip.querySelectorAll('.popover-item').forEach((candidate) => {
                    const isActive = candidate === item;
                    candidate.classList.toggle('active', isActive);
                    candidate.setAttribute('aria-selected', isActive ? 'true' : 'false');
                });
                const labelMap = { '': '状态：全部', running: '状态：运行中', healthy: '状态：健康', failed: '状态：最近失败', paused: '状态：已暂停' };
                chip.querySelector('[data-label]').textContent = labelMap[value];
                chip.classList.toggle('has-value', value !== '');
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

        on(chip, 'keydown', (e) => {
            const items = Array.from(chip.querySelectorAll('.popover-item'));
            const isOpen = chip.classList.contains('open');
            if (!isOpen && (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown')) {
                e.preventDefault();
                chip.click();
                return;
            }
            if (!isOpen) return;
            if (e.key === 'Escape') {
                e.preventDefault();
                chip.classList.remove('open');
                chip.setAttribute('aria-expanded', 'false');
                chip.focus();
            } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault();
                const cur = items.findIndex((item) => item === document.activeElement);
                const next = e.key === 'ArrowDown'
                    ? (cur + 1) % items.length
                    : (cur - 1 + items.length) % items.length;
                items[next]?.focus();
            } else if (e.key === 'Home') {
                e.preventDefault();
                items[0]?.focus();
            } else if (e.key === 'End') {
                e.preventDefault();
                items[items.length - 1]?.focus();
            } else if ((e.key === 'Enter' || e.key === ' ') && document.activeElement?.classList.contains('popover-item')) {
                e.preventDefault();
                document.activeElement.click();
                chip.focus();
            }
        });

        on(document, 'click', (e) => {
            if (!e.target.closest('.tasks-table-card .filter-chip')) {
                chip.classList.remove('open');
                chip.setAttribute('aria-expanded', 'false');
            }
        });
    }

    function bindEvents() {
        on($('#tasksTableBody'), 'click', async (e) => {
            const checkbox = e.target.closest('input[data-act="select"]');
            if (checkbox) {
                const { id } = checkbox.dataset;
                if (checkbox.checked) tableState.selected.add(id);
                else tableState.selected.delete(id);
                const row = checkbox.closest('.tasks-row');
                if (row) row.classList.toggle('is-selected', checkbox.checked);
                renderBulkBar();
                syncSelectAllState();
                return;
            }

            const toggle = e.target.closest('input[data-act="toggle"]');
            if (toggle) {
                const { id } = toggle.dataset;
                await Tasks.toggle(id, toggle.checked);
                const task = state.tasks.find((item) => item.id === id);
                if (task) task.enabled = toggle.checked;
                renderTable();
                renderTaskSummary();
                return;
            }

            const button = e.target.closest('[data-act]');
            if (!button) return;
            const { id } = button.dataset;
            const task = state.tasks.find((item) => item.id === id);
            if (!task) return;

            if (button.dataset.act === 'edit') {
                openTaskModal(task);
                return;
            }

            if (button.dataset.act === 'run') {
                toast(`▶ 任务「${task.name}」已开始执行`, 'info');
                try {
                    const res = await Tasks.run(id);
                    mergeRunResult(res);
                    renderTable();
                    renderTaskSummary();
                    toast(`完成，抓到 ${res.got} 条`, 'success');
                } catch (err) {
                    toast(`运行失败：${err.message}`, 'error');
                }
            }
        });

        on($('#tasksTableBody'), 'click', (e) => {
            if (e.target.closest('input, button, label')) return;
            const row = e.target.closest('.tasks-row');
            if (!row) return;
            const task = state.tasks.find((item) => item.id === row.dataset.id);
            if (task) openTaskModal(task);
        });

        on($('#tasksTableBody'), 'keydown', async (e) => {
            const rows = $$('#tasksTableBody .tasks-row');
            if (!rows.length) return;
            const idx = rows.findIndex((row) => row === document.activeElement);

            if (e.key === 'j' || e.key === 'ArrowDown') {
                e.preventDefault();
                const next = rows[Math.min(rows.length - 1, (idx < 0 ? 0 : idx + 1))];
                next?.focus();
                return;
            }

            if (e.key === 'k' || e.key === 'ArrowUp') {
                e.preventDefault();
                const prev = rows[Math.max(0, idx - 1)];
                prev?.focus();
                return;
            }

            if (e.key === 'Enter' && idx >= 0) {
                e.preventDefault();
                const task = state.tasks.find((item) => item.id === rows[idx].dataset.id);
                if (task) openTaskModal(task);
                return;
            }

            if (e.key.toLowerCase() === 'x' && idx >= 0 && !e.metaKey && !e.ctrlKey) {
                e.preventDefault();
                const task = state.tasks.find((item) => item.id === rows[idx].dataset.id);
                if (!task) return;
                task.enabled = !task.enabled;
                await Tasks.toggle(task.id, task.enabled);
                renderTable();
                renderTaskSummary();
                setTimeout(() => $$('#tasksTableBody .tasks-row')[idx]?.focus(), 0);
                return;
            }

            if (e.key.toLowerCase() === 'd' && (e.metaKey || e.ctrlKey) && idx >= 0) {
                e.preventDefault();
                const task = state.tasks.find((item) => item.id === rows[idx].dataset.id);
                if (!task) return;
                toast(`▶ 任务「${task.name}」已开始执行`, 'info');
                try {
                    const res = await Tasks.run(task.id);
                    mergeRunResult(res);
                    renderTable();
                    renderTaskSummary();
                    toast('运行完成', 'success');
                } catch (err) {
                    toast(`运行失败：${err.message}`, 'error');
                }
            }
        });

        on($('#tasksSelectAll'), 'change', (e) => {
            const list = getFilteredTasks();
            if (e.target.checked) list.forEach((task) => tableState.selected.add(task.id));
            else list.forEach((task) => tableState.selected.delete(task.id));
            renderTable();
        });

        on($('#tasksSearch'), 'input', (e) => {
            tableState.search = e.target.value;
            renderTable();
        });

        bindStatusFilterChip();

        on($('#bulkBar'), 'click', async (e) => {
            const button = e.target.closest('[data-bulk]');
            if (!button) return;
            const ids = getVisibleSelectedIds();
            const op = button.dataset.bulk;

            if (op === 'clear') {
                tableState.selected.clear();
                renderTable();
                return;
            }

            if (op === 'enable' || op === 'disable') {
                const enabled = op === 'enable';
                for (const id of ids) {
                    await Tasks.toggle(id, enabled);
                    const task = state.tasks.find((item) => item.id === id);
                    if (task) task.enabled = enabled;
                }
                tableState.selected.clear();
                renderTable();
                renderTaskSummary();
                toast(`已${enabled ? '启用' : '暂停'} ${ids.length} 个任务`, 'success');
                return;
            }

            if (op === 'run') {
                toast(`▶ 启动 ${ids.length} 个任务`, 'info');
                for (const id of ids) {
                    try {
                        mergeRunResult(await Tasks.run(id));
                    } catch {}
                }
                tableState.selected.clear();
                renderTable();
                renderTaskSummary();
                toast('批量运行完成', 'success');
                return;
            }

            if (op === 'delete') {
                if (!confirm(`确认删除选中的 ${ids.length} 个任务？此操作不可撤销`)) return;
                for (const id of ids) {
                    await Tasks.remove(id);
                }
                const removed = new Set(ids);
                state.tasks = state.tasks.filter((task) => !removed.has(task.id));
                tableState.selected.clear();
                renderTable();
                renderTaskSummary();
                toast('已删除', 'success');
            }
        });
    }

    return {
        bindEvents,
        renderTable,
    };
}
