import { $, $$, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { state } from '../../store/state.js';
import * as Tasks from '../../api/tasks.js';
import { toast } from '../../components/toast.js';
import { openModal, closeModal } from '../../components/modal.js';
import { renderCounts } from '../../components/heroStatus.js';

export function createTaskModalController({ renderTable, renderHealthSummary }) {
    const renderTaskSummary = () => {
        renderCounts(state.tasks);
        renderHealthSummary();
    };

    function normalizeKeywords(items) {
        if (!Array.isArray(items)) return [];
        const out = [];
        items.forEach((item) => {
            const keyword = String(item || '').trim();
            if (!keyword || out.includes(keyword)) return;
            out.push(keyword);
        });
        return out;
    }

    function renderKwTags() {
        const mount = $('#kwTags');
        if (!mount) return;
        mount.innerHTML = state.currentKeywords.map((keyword) => `
            <span class="kw-tag">#${escapeHtml(keyword)} <span class="kw-tag-x" data-kw="${escapeHtml(keyword)}">×</span></span>
        `).join('');
    }

    function appendKeyword(raw) {
        const next = String(raw || '').trim();
        if (!next) return;
        state.currentKeywords = normalizeKeywords([...state.currentKeywords, next]);
        renderKwTags();
    }

    function renderSections(selectedBySource = {}) {
        const mount = $('#taskSections');
        if (!mount) return;

        const activeSources = [...$$('#taskSources input:checked')].map((checkbox) => checkbox.value);
        if (!activeSources.length) {
            mount.innerHTML = '<div class="form-hint">请先选择来源</div>';
            return;
        }

        mount.innerHTML = activeSources.map((source) => {
            const sections = (state.meta.sections_by_source && state.meta.sections_by_source[source]) || [];
            const selected = new Set((selectedBySource && selectedBySource[source]) || []);
            if (!sections.length) {
                return `<div class="source-section-block"><div class="form-label">${escapeHtml(source)}</div><div class="form-hint">当前来源暂无可选板块</div></div>`;
            }
            return `
                <div class="source-section-block" data-source="${escapeHtml(source)}">
                    <div class="form-label">${escapeHtml(source)}</div>
                    <div class="chip-group">
                        ${sections.map((section) => `
                            <label class="chip-check">
                                <input type="checkbox" value="${escapeHtml(section)}" data-source="${escapeHtml(source)}" ${selected.has(section) ? 'checked' : ''}>
                                <span>${escapeHtml(section)}</span>
                            </label>
                        `).join('')}
                    </div>
                </div>
            `;
        }).join('');
    }

    function openTaskModal(task) {
        state.editingTaskId = task ? task.id : null;
        state.currentKeywords = task ? normalizeKeywords(task.keywords || []) : [];

        $('#taskModalTitle').textContent = task ? '编辑任务' : '新建任务';
        $('#taskName').value = task ? task.name : '';

        $$('#taskSources input').forEach((checkbox) => {
            checkbox.checked = task ? task.sources.includes(checkbox.value) : false;
        });
        $$('input[name="freq"]').forEach((radio) => {
            radio.checked = (task ? task.freq : 'daily') === radio.value;
        });

        renderSections(task ? task.sections_by_source || {} : {});
        renderKwTags();
        $('#kwInput').value = '';
        $('#btnDeleteTask').style.display = task ? '' : 'none';
        openModal('taskModal');
    }

    function bindEvents() {
        on($('#kwInput'), 'keydown', (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            appendKeyword(e.target.value);
            e.target.value = '';
        });

        on($('#kwTags'), 'click', (e) => {
            const button = e.target.closest('[data-kw]');
            if (!button) return;
            state.currentKeywords = state.currentKeywords.filter((keyword) => keyword !== button.dataset.kw);
            renderKwTags();
        });

        on($('#taskSources'), 'change', () => {
            const current = {};
            $$('#taskSections input[data-source]').forEach((checkbox) => {
                if (!checkbox.checked) return;
                const source = checkbox.dataset.source || '';
                current[source] = current[source] || [];
                current[source].push(checkbox.value);
            });
            renderSections(current);
        });

        on($('#btnSaveTask'), 'click', async () => {
            const name = $('#taskName').value.trim();
            if (!name) {
                toast('请输入任务名称', 'error');
                return;
            }

            const sources = [...$$('#taskSources input:checked')].map((checkbox) => checkbox.value);
            if (!sources.length) {
                toast('请至少选择一个来源', 'error');
                return;
            }

            const sectionsBySource = {};
            $$('#taskSections input[data-source]:checked').forEach((checkbox) => {
                const source = checkbox.dataset.source || '';
                if (!source) return;
                sectionsBySource[source] = sectionsBySource[source] || [];
                sectionsBySource[source].push(checkbox.value);
            });
            const freq = $('input[name="freq"]:checked').value;

            const payload = {
                id: state.editingTaskId || undefined,
                name,
                sources,
                sections_by_source: sectionsBySource,
                keywords: state.currentKeywords.slice(),
                freq,
            };
            const saved = await Tasks.upsert(payload);
            if (state.editingTaskId) {
                const task = state.tasks.find((item) => item.id === state.editingTaskId);
                if (task) Object.assign(task, saved);
                toast('已更新', 'success');
            } else {
                state.tasks.push(saved);
                toast('已创建任务', 'success');
            }
            renderTable();
            renderTaskSummary();
            closeModal('taskModal');
        });

        on($('#btnDeleteTask'), 'click', async () => {
            if (!state.editingTaskId) return;
            if (!confirm('确认删除这个任务？')) return;
            await Tasks.remove(state.editingTaskId);
            state.tasks = state.tasks.filter((task) => task.id !== state.editingTaskId);
            renderTable();
            renderTaskSummary();
            closeModal('taskModal');
            toast('已删除任务', 'success');
        });
    }

    return {
        bindEvents,
        openTaskModal,
    };
}
