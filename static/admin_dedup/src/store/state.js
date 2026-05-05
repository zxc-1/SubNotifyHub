// store/state.js —— admin_dedup 全局轻量状态
// 仅运行时使用, 不持久化; 由各 page 模块按需读写
// 数据形态对齐方案 §6.1

export const state = {
    ready: false,
    theme: 'dark',
    tab: 'duplicates',  // 'duplicates' | 'monitor' | 'settings'

    // ===== 扫描状态 =====
    scan: {
        status: 'idle',     // idle | queued | running | paused | done | cancelled | error
        target: '115',      // 115 | emby | all
        options: { videoOnly: true, recursive: true, pathFilter: '', embyLib: null, dir115: null },
        total: 0,
        scanned: 0,
        foundGroups: 0,
        currentPath: '',
        startedAt: 0,
        jobId: null,
    },

    // ===== 重复组列表 =====
    groups: {
        items: [],
        page: 1,
        pageSize: 50,
        total: 0,
        sort: 'reclaimable_size:desc',  // <field>:<asc|desc>; 后端接受 reclaimable_size/file_count/score_diff/total_size
        filters: {
            // 字段名与后端 query 参数对齐 (snake_case), 与 filterBar/duplicates 直接互通
            media_type: '',          // '' | movie | series | adult
            match_type: '',          // '' | exact | media_id | similarity
            path_filter: '',         // 路径片段筛选 (后端做 lower contains)
        },
        density: 'card',            // 'card' | 'compact'
        loading: false,
    },

    // ===== 抽屉 (重复组详情) =====
    drawer: {
        open: false,
        groupId: null,
        items: [],
        selected: new Set(),
        loading: false,
    },

    // ===== 监控 =====
    monitor: {
        config: null,
        logs: [],
        range: '24h',               // '24h' | '7d' | '30d'
        running: false,
        lastEventAt: 0,
        dirty: false,
    },

    // ===== 设置 =====
    settings: {
        templates: [],
        activeTemplate: null,
        schedule: null,
        notify: null,
        whitelist: { items: [], page: 1, pageSize: 20, total: 0 },
        operations: { items: [], page: 1, pageSize: 20, total: 0 },
        pending:    { items: [], page: 1, pageSize: 20, total: 0, selected: new Set() },
    },

    // ===== 顶层 KPI (来源: scan/status + groups stats) =====
    kpi: {
        groups: 0,
        files: 0,
        releasable: 0,    // bytes
        lastScanAt: 0,
    },
};
