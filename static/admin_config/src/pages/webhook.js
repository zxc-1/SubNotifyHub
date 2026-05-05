import { Icons } from '../components/icons.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { fieldList, fieldCheckbox } from '../components/fieldList.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';
import { testWebhook } from '../api/tests.js';
import { toast } from '../components/toast.js';

export const id = 'webhook';
export const name = 'Webhook';

export function render() {
    const svc = state.services.webhook || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="webhook">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.webhook}</span>
                    <div class="svc-panel-title">
                        <h2>Webhook 安全</h2>
                        <p>保护接入链路 · 限制可信来源</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" data-action="test-webhook">
                        ${Icons.checkCircle}
                        安全自检
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">认证</span>
                    </div>
                    ${fieldSecret({
                        id: 'settings_webhook_secret',
                        label: 'Webhook Secret',
                        placeholder: '用于验证请求签名',
                        hint: '客户端在 Header 中携带；留空表示不校验',
                    })}
                </section>
                <details class="svc-section" open>
                    <summary>来源限制</summary>
                    ${fieldList({
                        id: 'settings_webhook_allowed_ips',
                        label: '允许的 IP 地址',
                        placeholder: '1.2.3.4, 10.0.0.0/8',
                        hint: '逗号分隔；留空表示不限制',
                    })}
                    <div class="form-check-group">
                        ${fieldCheckbox({
                            id: 'settings_webhook_trust_proxy',
                            label: '信任代理头（X-Forwarded-For）',
                            hint: '若部署在反向代理后开启',
                        })}
                    </div>
                </details>
            </div>
        </article>
    `;
}

export async function onTest() {
    const t0 = performance.now();
    try {
        const data = await testWebhook();
        const ms = performance.now() - t0;
        const issues = (data && Array.isArray(data.issues)) ? data.issues : [];
        const summary = data
            ? `${data.secret_set ? 'Secret 已配' : '无 Secret'} · ${data.allowed_ips_count || 0} 个 IP`
            : '已检查';
        if (issues.length > 0) {
            toast(`Webhook 自检通过但有提醒：${issues.join('；')}`, 'warning');
            return { status: 'warn', latencyMs: ms, message: issues[0] };
        }
        toast(`Webhook 配置安全 · ${summary}`, 'success');
        return { status: 'ok', latencyMs: ms, message: summary };
    } catch (err) {
        toast(`Webhook 自检失败：${err.message}`, 'error');
        return { status: 'err', message: err.code || err.message };
    }
}
