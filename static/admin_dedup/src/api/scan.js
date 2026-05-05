// api/scan.js —— 扫描相关
import { get, post, BASE } from './client.js';

/**
 * 启动扫描
 * @param {Object} opts { target, video_only, recursive, path_filter, scope_cid, emby_library }
 * @returns {Promise<{task_id, status, message}>}
 */
export function startScan(opts = {}) {
    // 后端 ``POST /scan/start`` 接收 ``ScanStartRequest`` JSON body (PR: H4 根治).
    // 历史上参数走 query string, 长 path_filter / emby_library 受 URL 长度限制.
    const body = {
        target: opts.target || 'all',
        video_only: opts.video_only !== false,
        recursive: opts.recursive !== false,
        path_filter: opts.path_filter || null,
        scope_cid: opts.scope_cid != null ? opts.scope_cid : null,
        emby_library: opts.emby_library || null,
    };
    return post('/scan/start', null, body);
}

/** 查询当前活动任务 (页面刷新后恢复进度) */
export function getActiveScan() {
    return get('/scan/active');
}

/** 查询扫描任务状态 */
export function getScanStatus(taskId) {
    return get(`/scan/${encodeURIComponent(taskId)}`);
}

/** 取消扫描 */
export function cancelScan(taskId) {
    return post(`/scan/${encodeURIComponent(taskId)}/cancel`);
}

/** 暂停扫描 */
export function pauseScan(taskId) {
    return post(`/scan/${encodeURIComponent(taskId)}/pause`);
}

/** 继续扫描 */
export function resumeScan(taskId) {
    return post(`/scan/${encodeURIComponent(taskId)}/resume`);
}

const TERMINAL_STATES = new Set(['completed', 'failed', 'cancelled', 'done']);

/**
 * 轮询封装: 每隔 intervalMs 调一次 getScanStatus, 直到状态终态或 abort
 * @returns {{ stop: () => void, promise: Promise }}
 */
export function pollScanStatus(taskId, { intervalMs = 1500, onTick, onDone, onError } = {}) {
    let stopped = false;
    let timer = null;
    let consecutiveFailures = 0;

    const promise = new Promise((resolve, reject) => {
        const tick = async () => {
            if (stopped) return;
            try {
                const status = await getScanStatus(taskId);
                consecutiveFailures = 0;
                if (typeof onTick === 'function') onTick(status);
                if (status && TERMINAL_STATES.has(String(status.status).toLowerCase())) {
                    if (typeof onDone === 'function') onDone(status);
                    resolve(status);
                    return;
                }
            } catch (err) {
                consecutiveFailures++;
                if (consecutiveFailures >= 5) {
                    if (typeof onError === 'function') onError(err);
                    reject(err);
                    return;
                }
            }
            timer = setTimeout(tick, intervalMs);
        };
        tick();
    });

    return {
        promise,
        stop() {
            stopped = true;
            if (timer) { clearTimeout(timer); timer = null; }
        },
    };
}

/**
 * 流式扫描进度: 优先用 SSE (Server-Sent Events), 不支持或建立失败时自动回退到轮询.
 *
 * 后端实现见 services/dedup/api/scan.py:scan_progress_sse, 推 'progress' / 'complete' / 'scan_error' 三种业务 event.
 * 失败回退覆盖以下情况:
 *   - 浏览器无 EventSource (理论上现代浏览器都有)
 *   - SSE 建立连接失败时会回退轮询 (network error / 后端禁用了 sse-starlette)
 *
 * @param {string} taskId
 * @param {Object} options { onTick, onDone, onError, intervalMs (回退轮询间隔) }
 * @returns {{ stop: () => void, promise: Promise }}
 */
export function streamScanStatus(taskId, { onTick, onDone, onError, intervalMs = 1500 } = {}) {
    let es = null;
    let fallbackPoll = null;
    let stopped = false;
    let firstProgressReceived = false;
    let errorBeforeFirstProgress = 0;

    const startFallback = (reason) => {
        if (stopped) return;
        if (fallbackPoll) return;
        // 静默回退到轮询; 不通过 onError 抛出, 避免 UI 误以为扫描挂了
        fallbackPoll = pollScanStatus(taskId, { intervalMs, onTick, onDone, onError });
    };

    const promise = new Promise((resolve, reject) => {
        if (typeof EventSource === 'undefined') {
            startFallback('no-eventsource');
            fallbackPoll.promise.then(resolve, reject);
            return;
        }

        try {
            const url = new URL(`${BASE}/scan/${encodeURIComponent(taskId)}/sse`, location.origin);
            es = new EventSource(url, { withCredentials: true });
        } catch (err) {
            startFallback('eventsource-ctor-failed');
            fallbackPoll.promise.then(resolve, reject);
            return;
        }

        const closeEs = () => {
            try { if (es) es.close(); } catch { /* ignore */ }
            es = null;
        };

        es.addEventListener('progress', (ev) => {
            firstProgressReceived = true;
            try {
                const data = JSON.parse(ev.data);
                if (typeof onTick === 'function') onTick(data);
            } catch { /* ignore malformed */ }
        });

        es.addEventListener('complete', (ev) => {
            firstProgressReceived = true;
            let data = null;
            try { data = JSON.parse(ev.data); } catch { /* ignore */ }
            closeEs();
            if (typeof onDone === 'function' && data) onDone(data);
            resolve(data);
        });

        es.addEventListener('scan_error', (ev) => {
            let data = {};
            try { data = JSON.parse(ev.data); } catch { /* ignore */ }
            closeEs();
            const err = new Error(data.message || '扫描任务不存在');
            err.code = data.code || 'dedup.scan.error';
            err.taskId = data.task_id || taskId;
            if (typeof onError === 'function') onError(err);
            reject(err);
        });

        es.addEventListener('error', (ev) => {
            // SSE 连接错误. 在收到首次 progress 前算"建立失败", 直接回退到轮询.
            if (!firstProgressReceived) {
                errorBeforeFirstProgress++;
                if (errorBeforeFirstProgress >= 1) {
                    closeEs();
                    startFallback('sse-error-before-first-progress');
                    fallbackPoll.promise.then(resolve, reject);
                }
                return;
            }
            // 已经收到过 progress, 视为中途断线: 回退到轮询继续追终态.
            closeEs();
            startFallback('sse-error-after-progress');
            fallbackPoll.promise.then(resolve, reject);
        });
    });

    return {
        promise,
        stop() {
            stopped = true;
            try { if (es) es.close(); } catch { /* ignore */ }
            es = null;
            if (fallbackPoll) fallbackPoll.stop();
        },
    };
}
