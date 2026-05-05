import { Icons } from '../components/icons.js';
import { fieldInput } from '../components/fieldInput.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { fieldCheckbox } from '../components/fieldList.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';
import { testMediaHelp } from '../api/tests.js';
import { toast } from '../components/toast.js';

export const id = 'forward';
export const name = 'Forward Bridge';

export function render() {
    const svc = state.services.forward || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="forward">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.forward}</span>
                    <div class="svc-panel-title">
                        <h2>Forward Bridge</h2>
                        <p>转发桥 · MediaHelp · 鉴权</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" data-action="test-mediahelp">
                        ${Icons.checkCircle}
                        测试 MediaHelp
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">Bridge</span>
                    </div>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'forward_enabled',       label: '启用 Forward Bridge' })}
                        ${fieldCheckbox({ id: 'forward_debug',         label: '调试模式' })}
                        ${fieldCheckbox({ id: 'forward_season_filter', label: '启用季度过滤' })}
                    </div>
                    ${fieldInput({
                        id: 'forward_sub_cache_ttl',
                        label: '订阅缓存 TTL（秒）',
                        type: 'number', min: 0,
                    })}
                </section>
                <details class="svc-section" open>
                    <summary>MediaHelp</summary>
                    ${fieldInput({
                        id: 'forward_mediahelp_base',
                        label: 'MediaHelp 地址',
                        type: 'url',
                        placeholder: 'http://192.168.1.100:8000',
                    })}
                    <div class="svc-grid-2">
                        ${fieldInput({
                            id: 'forward_mediahelp_username',
                            label: 'MediaHelp 用户名',
                            placeholder: '登录用户名',
                        })}
                        ${fieldSecret({
                            id: 'forward_mediahelp_password',
                            label: 'MediaHelp 密码',
                            placeholder: '留空表示不修改',
                        })}
                    </div>
                </details>
                <details class="svc-section">
                    <summary>鉴权</summary>
                    ${fieldSecret({
                        id: 'forward_token',
                        label: 'Bridge Token',
                        placeholder: '留空表示不修改',
                    })}
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'forward_allow_no_token',      label: '允许无 Token 访问' })}
                        ${fieldCheckbox({ id: 'forward_allow_public_notify', label: '允许公开通知' })}
                    </div>
                </details>
            </div>
        </article>
    `;
}

export async function onTest() {
    const t0 = performance.now();
    try {
        await testMediaHelp();
        const ms = performance.now() - t0;
        toast('MediaHelp 连接成功', 'success');
        return { status: 'ok', latencyMs: ms };
    } catch (err) {
        toast(`MediaHelp 连接失败：${err.message}`, 'error');
        return { status: 'err', message: err.code || err.message };
    }
}
