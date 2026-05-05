// 全局状态：与 admin_crawler/src/store/state.js 同形态
export const state = {
    originalData: {},               // 后端最近一次返回的快照
    currentData: {},                // 用户当前编辑中的副本
    services: {                     // 各 service 的连接状态：{ status: 'idle'|'loading'|'ok'|'warn'|'err', latency, message, ts }
        emby:     { status: 'idle' },
        tmdb:     { status: 'idle' },
        webhook:  { status: 'idle' },
        notifier: { status: 'idle' },
        telegram: { status: 'idle' },
        cloud115: { status: 'idle' },
        forward:  { status: 'idle' },
        hdhive:   { status: 'idle' },
    },
    activeService: 'emby',
    lastSavedAt: null,
};
