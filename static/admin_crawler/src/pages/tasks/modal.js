import { $, $$, on } from '../../utils/dom.js';
import { escapeHtml } from '../../utils/escape.js';
import { state } from '../../store/state.js';
import * as Tasks from '../../api/tasks.js';
import { toast } from '../../components/toast.js';
import { openModal, closeModal } from '../../components/modal.js';
import { renderCounts } from '../../components/heroStatus.js';
import { SOURCE_MAP } from '../../utils/sourceMap.js';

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

    function sourceMeta(sourceId) {
        const sources = Array.isArray(state.meta.sources) ? state.meta.sources : [];
        return sources.find((source) => source.id === sourceId) || null;
    }

    function sourceLabel(sourceId) {
        const source = SOURCE_MAP.find((item) => item.id === sourceId);
        return source?.label || sourceMeta(sourceId)?.label || sourceId;
    }

    function selectedSourceIds() {
        return [...$$('#taskSources input:checked')].map((checkbox) => checkbox.value);
    }

    function pageLimitMetaForSelection() {
        const sources = selectedSourceIds();
        const metas = sources.map(sourceMeta).filter(Boolean);
        const supported = metas.filter((source) => source.supports_page_limit);
        if (!supported.length) {
            return {
                defaultLimit: 1,
                maxLimit: 1,
                supportsPageLimit: false,
                sourceLabel: metas[0]?.label || sources[0] || '',
            };
        }
        const first = supported[0];
        return {
            defaultLimit: Number(first.default_page_limit || 1),
            maxLimit: Math.min(...supported.map((source) => Number(source.max_page_limit || 1))),
            supportsPageLimit: true,
            sourceLabel: first.label || first.id || '',
        };
    }

    function clampPageLimit(value, meta) {
        const maxLimit = Math.max(1, Number(meta.maxLimit || 1));
        const parsed = Number(value || meta.defaultLimit || 1);
        const safe = Number.isFinite(parsed) ? parsed : Number(meta.defaultLimit || 1);
        return Math.max(1, Math.min(maxLimit, Math.trunc(safe)));
    }

    function updatePageLimitControl({ preserve = true } = {}) {
        const input = $('#taskPageLimit');
        if (!input) return;
        const meta = pageLimitMetaForSelection();
        input.max = String(meta.maxLimit);
        input.min = '1';
        input.disabled = !meta.supportsPageLimit;
        const next = preserve && input.value ? input.value : meta.defaultLimit;
        input.value = String(clampPageLimit(next, meta));
        const hint = $('#taskPageLimitHint');
        if (hint) {
            hint.textContent = meta.supportsPageLimit
                ? `${meta.sourceLabel || '当前来源'} 默认 ${meta.defaultLimit} 页，最多 ${meta.maxLimit} 页。`
                : '当前来源不支持分页抓取，保存时固定为 1 页。';
        }
    }

    function renderSourceChoices(task) {
        const mount = $('#taskSources');
        if (!mount) return;
        const sources = SOURCE_MAP.map((item) => sourceMeta(item.id)).filter(Boolean);
        mount.innerHTML = sources.map((source) => {
            const id = escapeHtml(source.id || '');
            const label = escapeHtml(source.label || source.id || '');
            const defaultSource = state.meta.defaults && state.meta.defaults.source;
            const checked = task ? (task.sources || []).includes(source.id) : source.id === defaultSource;
            return `<label class="chip-check"><input type="checkbox" value="${id}" ${checked ? 'checked' : ''}><span>${label}</span></label>`;
        }).join('');
    }

    function renderSections(selectedBySource = {}) {
        const mount = $('#taskSections');
        if (!mount) return;

        const activeSources = selectedSourceIds();
        if (!activeSources.length) {
            mount.innerHTML = '<div class="form-hint">请先选择来源</div>';
            return;
        }

        mount.innerHTML = activeSources.map((source) => {
            const sections = (state.meta.sections_by_source && state.meta.sections_by_source[source]) || [];
            const selected = new Set((selectedBySource && selectedBySource[source]) || []);
            if (!sections.length) {
                return `<div class="source-section-block"><div class="form-label">${escapeHtml(sourceLabel(source))}</div><div class="form-hint">当前来源暂无可选板块</div></div>`;
            }
            return `
                <div class="source-section-block" data-source="${escapeHtml(source)}">
                    <div class="form-label">${escapeHtml(sourceLabel(source))}</div>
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

        renderSourceChoices(task);
        $$('#taskSources input').forEach((checkbox) => {
            const defaultSource = state.meta.defaults && state.meta.defaults.source;
            checkbox.checked = task ? task.sources.includes(checkbox.value) : checkbox.value === defaultSource;
        });
        $$('input[name="freq"]').forEach((radio) => {
            radio.checked = (task ? task.freq : 'daily') === radio.value;
        });

        renderSections(task ? task.sections_by_source || {} : {});
        updatePageLimitControl({ preserve: false });
        if (task && $('#taskPageLimit')) {
            $('#taskPageLimit').value = String(clampPageLimit(task.page_limit, pageLimitMetaForSelection()));
        }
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
            updatePageLimitControl({ preserve: false });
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
            const pageLimit = clampPageLimit($('#taskPageLimit')?.value, pageLimitMetaForSelection());

            const payload = {
                id: state.editingTaskId || undefined,
                name,
                sources,
                sections_by_source: sectionsBySource,
                keywords: state.currentKeywords.slice(),
                page_limit: pageLimit,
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
