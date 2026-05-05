import { get, post } from './client.js';

// 测试连接超时分级：本地自检快、走网络/外部 API 慢
const TIMEOUT_FAST = 5000;   // notifier / webhook 之类纯本地组装/读 settings
const TIMEOUT_NET = 12000;   // emby / cloud115 / mediahelp / telegram getMe 走外网

// Emby：POST 带 url/key
export function testEmby({ url, key }, timeoutMs = TIMEOUT_NET) {
    return post('/test/emby', { url, key }, {}, { timeoutMs });
}

// 115：GET（用当前已保存的 cookie 探活）
export function test115(timeoutMs = TIMEOUT_NET) {
    return get('/test/cloud115', {}, { timeoutMs });
}

// MediaHelp（forward 用）：GET
export function testMediaHelp(timeoutMs = TIMEOUT_NET) {
    return get('/test/mediahelp', {}, { timeoutMs });
}

// Telegram getMe：POST 可带 { token } 验证 form 内当前值；留空回退后端 settings
export function testTelegram({ token } = {}, timeoutMs = TIMEOUT_NET) {
    const body = token ? { token } : {};
    return post('/test/telegram', body, {}, { timeoutMs });
}

// Notifier 注册组装自检：GET（纯本地）
export function testNotifier(timeoutMs = TIMEOUT_FAST) {
    return get('/test/notifier', {}, { timeoutMs });
}

// Webhook 安全配置自检：GET（纯本地）
export function testWebhook(timeoutMs = TIMEOUT_FAST) {
    return get('/test/webhook', {}, { timeoutMs });
}
