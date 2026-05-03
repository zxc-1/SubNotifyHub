// 全局轻量状态：仅运行时使用，不做持久化
export const state = {
    posters: [],
    tasks: [],
    meta: { sources: [], sections_by_source: {} },
    settings: null,
    editingTaskId: null,
    currentKeywords: [],
    filters: { source: '', time: 'all', sort: 'newest' },
    page: 1,
    pageSize: 25,  // 默认 5 列 × 5 行，init 时按实际列数重算
    filteredCache: [],
    // 任务页 dashboard
    dash: { range: 'day', view: 'sections', data: null, dbSource: 'sht' },
};
