// pages/duplicates/filterBar.js —— Tab1 顶部筛选条 (chip 多个 + 排序 + 密度 + 计数)
import { $, on } from '../../utils/dom.js';
import { Icons } from '../../components/icons.js';
import { createFilterChip } from '../../components/filterChip.js';
import { state } from '../../store/state.js';

let _onChange = null;
let _chips = {};
let _container = null;

const FILTER_DEFS = {
    media_type: {
        label: '媒体类型',
        options: [
            { value: 'movie',  label: '电影' },
            { value: 'series', label: '剧集' },
            { value: 'adult',  label: '成人' },
        ],
    },
    match_type: {
        label: '匹配方式',
        options: [
            { value: 'exact',      label: '完全相同 (sha1)' },
            { value: 'media_id',   label: '同一作品' },
            { value: 'similarity', label: '相似度' },
        ],
    },
};

const SORT_OPTIONS = [
    { value: 'reclaimable_size:desc', label: '可释空间 ↓' },
    { value: 'reclaimable_size:asc',  label: '可释空间 ↑' },
    { value: 'total_size:desc',       label: '总大小 ↓' },
    { value: 'file_count:desc',       label: '文件数 ↓' },
    { value: 'score_diff:desc',       label: '评分差 ↓' },
];

const DENSITY_OPTIONS = [
    { value: 'card',    label: '卡片' },
    { value: 'compact', label: '紧凑' },
];

export function initFilterBar(rootSelector, { onChange } = {}) {
    _onChange = onChange;
    _container = $(rootSelector);
    if (!_container) return;

    _container.innerHTML = `
        <span class="dedup-filter-meta" id="filterCount">${Icons.layers} <b>0</b> 组 · <b>0</b> 文件 · <b>--</b> 可释</span>
        <div class="dedup-filter-spacer"></div>
        <div class="filter-chip-host" id="chipHost"></div>
    `;
    const host = $('#chipHost', _container);

    _chips.media_type = createFilterChip(host, {
        label: FILTER_DEFS.media_type.label,
        options: FILTER_DEFS.media_type.options,
        defaultValue: state.groups.filters.media_type || '',
        onChange: (v) => fire({ media_type: v }),
    });
    _chips.match_type = createFilterChip(host, {
        label: FILTER_DEFS.match_type.label,
        options: FILTER_DEFS.match_type.options,
        defaultValue: state.groups.filters.match_type || '',
        onChange: (v) => fire({ match_type: v }),
    });
    _chips.sort = createFilterChip(host, {
        label: '排序',
        options: SORT_OPTIONS,
        defaultValue: state.groups.sort || 'reclaimable_size:desc',
        onChange: (v) => fire({ sort: v }),
    });
    _chips.density = createFilterChip(host, {
        label: '密度',
        options: DENSITY_OPTIONS,
        defaultValue: state.groups.density || 'card',
        onChange: (v) => fire({ density: v }),
    });
}

function fire(patch) {
    if (typeof _onChange === 'function') _onChange(patch);
}

export function updateMeta({ groups = 0, files = 0, releasable = '--' } = {}) {
    const el = $('#filterCount');
    if (!el) return;
    const bs = el.querySelectorAll('b');
    if (bs[0]) bs[0].textContent = String(groups);
    if (bs[1]) bs[1].textContent = String(files);
    if (bs[2]) bs[2].textContent = String(releasable);
}
