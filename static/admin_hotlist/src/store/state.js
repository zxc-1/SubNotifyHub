// store/state.js —— admin_hotlist 全局轻量状态
export const state = {
    ready: false,
    tab: 'mysubs',           // 'mysubs' | 'builtins' | 'defaults'
    range: '24h',            // '24h' | '7d' | '30d'

    // 数据
    subs: [],
    builtins: [],
    snapshots: {},           // { [list_key]: snapshot }
    ignoreCounts: {},        // { 'chat:list_key': N }
    defaultRules: {},
    prefChatId: Number(window.__HOTLIST_BOOTSTRAP__?.pref_chat_id || 0),

    // Tab1 过滤
    filters: {
        search: '',
        status: '',          // '' | 'active' | 'paused' | 'error'
        media: '',           // '' | 'movie' | 'tv'
        mode: '',            // '' | 'incremental' | 'digest'
    },

    // 抽屉 (单订阅条目详情)
    drawer: {
        open: false,
        listKey: null,
        chatId: null,
        items: [],
    },

    // 默认规则编辑 dirty 状态
    dirty: {
        active: false,
        initialized: false,
        original: {},
        current: {},
    },

    // 编辑订阅规则
    editing: {
        listKey: null,
        chatId: null,
    },
};
