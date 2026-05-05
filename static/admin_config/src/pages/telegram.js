import { Icons } from '../components/icons.js';
import { fieldInput } from '../components/fieldInput.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { fieldList, fieldCheckbox } from '../components/fieldList.js';
import { fieldSelect } from '../components/fieldSegment.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';
import { testTelegram } from '../api/tests.js';
import { toast } from '../components/toast.js';
import { isMaskedString } from '../utils/format.js';

export const id = 'telegram';
export const name = 'Telegram';

export function render() {
    const svc = state.services.telegram || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="telegram">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.telegram}</span>
                    <div class="svc-panel-title">
                        <h2>Telegram Bot</h2>
                        <p>凭证 · 模式 · 访问控制</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" data-action="test-telegram">
                        ${Icons.checkCircle}
                        测试 getMe
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">凭证</span>
                    </div>
                    ${fieldSecret({
                        id: 'telegram_bot_token',
                        label: 'Bot Token',
                        placeholder: '从 @BotFather 获取',
                        hint: '格式 123456:ABC-DEF...',
                    })}
                    ${fieldInput({
                        id: 'telegram_chat_id',
                        label: 'Chat ID',
                        placeholder: '目标聊天 ID（用户/群组/频道）',
                        hint: '群组 ID 通常以 - 开头',
                    })}
                </section>
                <details class="svc-section" open>
                    <summary>运行模式</summary>
                    <div class="svc-grid-2">
                        ${fieldSelect({
                            id: 'telegram_bot_mode',
                            label: '运行模式',
                            options: [
                                { value: 'polling', label: 'Polling（轮询）' },
                                { value: 'webhook', label: 'Webhook' },
                            ],
                        })}
                        ${fieldInput({
                            id: 'telegram_poll_timeout',
                            label: '轮询超时（秒）',
                            type: 'number', min: 1, max: 60,
                        })}
                    </div>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'telegram_inbound_enabled', label: '启用入站消息处理' })}
                        ${fieldCheckbox({ id: 'telegram_outbox_enabled',  label: '启用出站消息发送' })}
                    </div>
                </details>
                <details class="svc-section">
                    <summary>访问控制</summary>
                    ${fieldList({
                        id: 'telegram_allowed_user_ids',
                        label: '允许的用户 ID',
                        placeholder: '12345, 67890',
                        hint: '逗号分隔；留空表示不限制',
                    })}
                    ${fieldSecret({
                        id: 'telegram_webhook_secret',
                        label: 'Webhook Secret',
                        placeholder: 'Webhook 验证密钥（仅 webhook 模式）',
                    })}
                </details>
            </div>
        </article>
    `;
}

export async function onTest() {
    const t0 = performance.now();
    // 优先用表单当前值（"先验证再保存"）；mask 值或空字符串回退后端 settings
    const formToken = (document.getElementById('telegram_bot_token')?.value || '').trim();
    if (!formToken) {
        toast('请先填写 Telegram Bot Token', 'warning');
        return { status: 'warn', message: '未配置 TG_BOT_TOKEN' };
    }
    const usable = formToken && !isMaskedString(formToken) ? formToken : '';
    try {
        const data = await testTelegram({ token: usable });
        const ms = performance.now() - t0;
        const uname = (data && data.username) ? `@${data.username}` : '在线';
        toast(`Telegram 连接成功 · ${uname}`, 'success');
        return { status: 'ok', latencyMs: ms, message: uname };
    } catch (err) {
        toast(`Telegram 测试失败：${err.message}`, 'error');
        return { status: 'err', message: err.code || err.message };
    }
}
