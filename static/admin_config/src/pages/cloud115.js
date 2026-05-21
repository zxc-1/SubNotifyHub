import { Icons } from '../components/icons.js';
import { fieldInput } from '../components/fieldInput.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { fieldCheckbox } from '../components/fieldList.js';
import { fieldSelect } from '../components/fieldSegment.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';
import { test115 } from '../api/tests.js';
import { startQrLogin, pollQrLogin } from '../api/cloud115.js';
import { openModal, closeModal } from '../components/modal.js';
import { toast } from '../components/toast.js';
import { escapeHtml } from '../utils/escape.js';
import { $ } from '../utils/dom.js';

export const id = 'cloud115';
export const name = '115 网盘';

let qrPollAbort = false;
let qrPollSessionId = 0;

function getQrModal() {
    return document.getElementById('cloud115QrModal');
}

function isQrModalOpen() {
    const modal = getQrModal();
    return !!modal && modal.classList.contains('open');
}

function beginQrPollSession() {
    qrPollAbort = false;
    qrPollSessionId += 1;
    return qrPollSessionId;
}

function isQrPollSessionActive(sessionId) {
    return sessionId === qrPollSessionId && !qrPollAbort;
}

function isQrPollAlive(sessionId) {
    return isQrPollSessionActive(sessionId) && isQrModalOpen();
}

function observeQrModalClose(sessionId) {
    const modal = getQrModal();
    if (!modal || typeof MutationObserver !== 'function') {
        return () => {};
    }
    const observer = new MutationObserver(() => {
        if (!modal.classList.contains('open')) {
            abortQrLogin(sessionId);
        }
    });
    observer.observe(modal, { attributes: true, attributeFilter: ['class'] });
    return () => observer.disconnect();
}

export function render() {
    const svc = state.services.cloud115 || { status: 'idle' };
    const qrOptions = (window.__CLOUD115_QR_APP_OPTIONS__ || [{ value: 'alipaymini', label: '支付宝小程序' }]);
    return `
        <article class="svc-panel" data-panel="cloud115">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.cloud}</span>
                    <div class="svc-panel-title">
                        <h2>115 网盘</h2>
                        <p>Cookie · 扫码登录 · 去重策略</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" data-action="test-cloud115">
                        ${Icons.checkCircle}
                        健康检查
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">凭证</span>
                    </div>
                    ${fieldSecret({
                        id: 'cloud115_cookie',
                        label: '115 Cookie',
                        placeholder: '115 登录 Cookie',
                        hint: '可从浏览器开发者工具复制；或使用下方扫码登录自动填入',
                    })}
                    <div class="svc-grid-2">
                        ${fieldSelect({
                            id: 'cloud115_qr_app',
                            label: '扫码登录方式',
                            options: qrOptions,
                        })}
                        <div class="form-group">
                            <label class="form-label">扫码操作</label>
                            <button class="btn btn-secondary" data-action="show-qr-login" type="button" style="width: 100%; justify-content: center;">
                                ${Icons.qrcode}
                                打开扫码登录
                            </button>
                        </div>
                    </div>
                </section>
                <details class="svc-section" open>
                    <summary>去重</summary>
                    <div class="svc-grid-2">
                        ${fieldSelect({
                            id: 'cloud115_dup_mode',
                            label: '去重模式',
                            options: [
                                { value: '',       label: '默认' },
                                { value: 'count',  label: '计数模式' },
                                { value: 'window', label: '时间窗口模式' },
                            ],
                        })}
                        ${fieldInput({ id: 'cloud115_dup_window', label: '去重窗口（分钟）', type: 'number', min: 1 })}
                    </div>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'cloud115_health_enabled', label: '启用健康检查' })}
                        ${fieldCheckbox({ id: 'cloud115_poll_on_submit', label: '提交后轮询状态' })}
                    </div>
                </details>
                <details class="svc-section">
                    <summary>Rapid 转存（实验）</summary>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'cloud115_rapid_enabled', label: '启用 Rapid 转存入口' })}
                        ${fieldCheckbox({ id: 'cloud115_rapid_allow_hybrid_hash', label: '允许流式计算 SHA1 后秒传' })}
                    </div>
                    <div class="svc-grid-2">
                        ${fieldInput({
                            id: 'cloud115_rapid_openlist_base_url',
                            label: 'OpenList Base URL',
                            placeholder: 'https://openlist.example.test',
                        })}
                        ${fieldSecret({
                            id: 'cloud115_rapid_openlist_token',
                            label: 'OpenList Token',
                            placeholder: 'OpenList API Token',
                            hint: '敏感字段，只写入请求体，不在页面 diff 中明文展示',
                        })}
                    </div>
                    <div class="svc-grid-2">
                        ${fieldInput({
                            id: 'cloud115_rapid_hybrid_max_bytes',
                            label: 'Hybrid 最大字节数',
                            type: 'number',
                            min: 0,
                        })}
                        ${fieldInput({
                            id: 'cloud115_rapid_upload_fallback_max_bytes',
                            label: '上传 fallback 最大字节数',
                            type: 'number',
                            min: 0,
                        })}
                    </div>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'cloud115_rapid_upload_fallback_enabled', label: '允许 rapid miss 后上传 fallback' })}
                    </div>
                    ${fieldInput({
                        id: 'cloud115_rapid_dynamic_openlist_providers',
                        label: '动态 OpenList provider 白名单',
                        placeholder: 'quark_share, uc_share',
                        hint: '逗号分隔；只允许可信内部配置，不信任外部用户传入 provider_hint',
                    })}
                    <div class="svc-grid-3">
                        ${fieldInput({ id: 'cloud115_rapid_batch_max_concurrency', label: '批量并发上限', type: 'number', min: 1, max: 8 })}
                        ${fieldInput({ id: 'cloud115_rapid_temp_resource_ttl_seconds', label: '临时资源 TTL（秒）', type: 'number', min: 60 })}
                        ${fieldInput({ id: 'cloud115_rapid_cleanup_batch_size', label: '清理批大小', type: 'number', min: 1 })}
                    </div>
                </details>
            </div>
        </article>
    `;
}

export async function onTest() {
    const t0 = performance.now();
    try {
        const data = await test115();
        const ms = performance.now() - t0;
        const uid = data && data.uid ? `UID=${data.uid}` : '在线';
        toast(`115 云盘可用 · ${uid}`, 'success');
        return { status: 'ok', latencyMs: ms, message: uid };
    } catch (err) {
        toast(`115 云盘不可用：${err.message}`, 'error');
        return { status: 'err', message: err.code || err.message };
    }
}

// QR 登录入口（被 main.js 委托调用）
export async function showQrLogin() {
    const sessionId = beginQrPollSession();
    openModal('cloud115QrModal');
    const onModalClose = (e) => {
        if (e.detail && e.detail.id === 'cloud115QrModal') {
            abortQrLogin(sessionId);
        }
    };
    document.addEventListener('modal:close', onModalClose);
    const stopWatchingModal = observeQrModalClose(sessionId);

    try {
        const statusEl = $('#cloud115QrStatus');
        const imgEl = $('#cloud115QrImg');
        if (statusEl) statusEl.textContent = '正在生成二维码...';
        if (imgEl) imgEl.removeAttribute('src');

        const app = ($('#cloud115_qr_app')?.value || 'alipaymini').trim();
        let qid = '', qtoken = '';
        try {
            const data = await startQrLogin(app);
            if (!isQrPollAlive(sessionId)) return;
            qid = data.qid || '';
            qtoken = data.qtoken || '';
            if (imgEl && data.png_base64) imgEl.src = 'data:image/png;base64,' + data.png_base64;
            if (statusEl) statusEl.textContent = '请使用 115 App 扫码（二维码有效期较短，请尽快完成）';
        } catch (err) {
            if (!isQrPollSessionActive(sessionId)) return;
            if (statusEl) statusEl.textContent = '生成二维码失败：' + err.message;
            toast(`扫码登录失败：${err.message}`, 'error');
            return;
        }

        const startedAt = Date.now();
        const maxMs = 2 * 60 * 1000;
        while (Date.now() - startedAt < maxMs) {
            if (!isQrPollAlive(sessionId)) return;
            await new Promise(r => setTimeout(r, 1500));
            if (!isQrPollAlive(sessionId)) return;
            try {
                const env = await pollQrLogin({ qid, qtoken });
                if (!isQrPollAlive(sessionId)) return;
                const success = !!env.success;
                const data = success
                    ? (env.data || {})
                    : ((env.error && env.error.details && env.error.details.payload) ? env.error.details.payload : {});
                const st = Number(data.status || 0);
                if (!success && st === 2) {
                    const reason = (env.error && env.error.message) ? String(env.error.message) : (data.detail || 'unknown');
                    if (statusEl) statusEl.textContent = '扫码完成，但未拿到 Cookie：' + reason;
                    toast('扫码完成但未获取到 Cookie', 'error');
                    return;
                }
                if (st === 2 && data.cookie) {
                    const cookieEl = $('#cloud115_cookie');
                    if (cookieEl) {
                        cookieEl.value = String(data.cookie);
                        cookieEl.dispatchEvent(new Event('input', { bubbles: true }));
                    }
                    if (statusEl) statusEl.textContent = '扫码成功，Cookie 已自动填入（请点击保存）';
                    toast('扫码成功，Cookie 已填入', 'success');
                    closeModal('cloud115QrModal');
                    return;
                }
                if (st === -1 || st === -2) {
                    if (statusEl) statusEl.textContent = '扫码失败：' + (data.detail || '已过期/已取消');
                    toast(`扫码失败：${data.detail || '已过期/已取消'}`, 'error');
                    return;
                }
                if (statusEl) statusEl.textContent = data.detail ? String(data.detail) : '等待扫码...';
            } catch (err) {
                if (!isQrPollAlive(sessionId)) return;
                // poll 错误不打断，下个 tick 重试
                // eslint-disable-next-line no-console
                console.warn('cloud115 qr poll', err);
            }
        }
        if (isQrPollSessionActive(sessionId) && statusEl) statusEl.textContent = '扫码超时，请关闭后重试';
    } finally {
        document.removeEventListener('modal:close', onModalClose);
        stopWatchingModal();
    }
}

export function abortQrLogin(sessionId = qrPollSessionId) {
    if (sessionId !== qrPollSessionId) return;
    qrPollAbort = true;
}

// 让 main.js 的 workspace 委托不再硬编码 cloud115 的 action
// （未来新 service 自己挂载 workspace action 即可）
export function mount(workspace) {
    if (!workspace) return;
    workspace.addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-action="show-qr-login"]');
        if (!btn) return;
        showQrLogin();
    });
}
