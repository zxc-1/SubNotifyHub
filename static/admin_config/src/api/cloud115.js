import { post, getEnvelope } from './client.js';

export function startQrLogin(app, timeoutMs = 12000) {
    return post('/cloud115/qrcode/start', { app }, {}, { timeoutMs });
}

// poll 接口必须用 envelope 形态：扫码完成但未拿到 cookie 的失败语义在 error.message 里
export function pollQrLogin({ qid, qtoken }, timeoutMs = 12000) {
    return getEnvelope('/cloud115/qrcode/poll', { qid, qtoken }, { timeoutMs });
}
