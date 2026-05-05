import { Icons } from '../components/icons.js';
import { fieldInput } from '../components/fieldInput.js';
import { fieldList, fieldCheckbox } from '../components/fieldList.js';
import { fieldSelect } from '../components/fieldSegment.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';
import { testNotifier } from '../api/tests.js';
import { toast } from '../components/toast.js';

export const id = 'notifier';
export const name = '通知器';

export function render() {
    const svc = state.services.notifier || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="notifier">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.bell}</span>
                    <div class="svc-panel-title">
                        <h2>通知器</h2>
                        <p>渠道 · 重试 · 聚合 · 去重</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" data-action="test-notifier">
                        ${Icons.checkCircle}
                        自检渠道注册
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">渠道</span>
                    </div>
                    ${fieldList({
                        id: 'notifier_notifier_types',
                        label: '通知类型',
                        placeholder: 'telegram, webhook, bark',
                        hint: '逗号分隔的渠道顺序',
                    })}
                    <div class="svc-grid-2">
                        ${fieldInput({ id: 'notifier_notifier_queue_size',     label: '队列大小', type: 'number', min: 10 })}
                        ${fieldInput({ id: 'notifier_notifier_concurrency',    label: '工作线程数', type: 'number', min: 1 })}
                        ${fieldInput({ id: 'notifier_notifier_timeout',        label: '渠道超时（秒）', type: 'number', min: 1, max: 120 })}
                        ${fieldInput({ id: 'notifier_notifier_enqueue_timeout', label: '入队超时（秒）', type: 'number', min: 0 })}
                    </div>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'notifier_notifier_parallel',    label: '并行发送到多渠道' })}
                        ${fieldCheckbox({ id: 'notifier_notifier_require_all', label: '要求所有渠道成功' })}
                        ${fieldCheckbox({ id: 'notifier_notifier_dry_run',     label: '测试模式（不实际发送）' })}
                    </div>
                </section>

                <details class="svc-section" open>
                    <summary>重试策略</summary>
                    <div class="svc-grid-2">
                        ${fieldInput({ id: 'notifier_notifier_max_retry',    label: '最大重试次数', type: 'number', min: 0 })}
                        ${fieldInput({ id: 'notifier_notifier_backoff_base', label: '退避基数（秒）', type: 'number', min: 0, step: '0.1' })}
                        ${fieldInput({ id: 'notifier_notifier_backoff_max',  label: '最大退避（秒）', type: 'number', min: 0 })}
                        ${fieldInput({ id: 'notifier_notifier_jitter',       label: '抖动比例', type: 'number', min: 0, max: 0.5, step: '0.01' })}
                    </div>
                </details>

                <details class="svc-section">
                    <summary>消息聚合</summary>
                    <div class="svc-grid-2">
                        ${fieldInput({ id: 'notifier_notifier_agg_window', label: '聚合窗口（秒）', type: 'number', min: 0 })}
                        ${fieldInput({ id: 'notifier_notifier_agg_max',    label: '最大聚合条数', type: 'number', min: 2 })}
                    </div>
                </details>

                <details class="svc-section">
                    <summary>去重策略</summary>
                    <div class="svc-grid-2">
                        ${fieldSelect({
                            id: 'notifier_episode_dedup_strategy',
                            label: '剧集去重策略',
                            options: [
                                { value: 'series', label: '按剧集' },
                                { value: 'path',   label: '按路径' },
                            ],
                        })}
                        ${fieldInput({ id: 'notifier_dedup_ttl', label: '去重 TTL（秒）', type: 'number', min: 0 })}
                        ${fieldInput({ id: 'notifier_dedup_max_size', label: '去重缓存大小', type: 'number', min: 100 })}
                    </div>
                    <div class="form-check-group">
                        ${fieldCheckbox({ id: 'notifier_dedup_persistent', label: '持久化去重（重启不丢失）' })}
                    </div>
                </details>
            </div>
        </article>
    `;
}

export async function onTest() {
    const t0 = performance.now();
    try {
        const data = await testNotifier();
        const ms = performance.now() - t0;
        const types = (data && Array.isArray(data.configured_types)) ? data.configured_types : [];
        const summary = types.length ? types.join(' + ') : 'telegram (默认)';
        const dryRun = data && data.dry_run ? '（DRY_RUN）' : '';
        toast(`通知器组装通过 · ${summary}${dryRun}`, 'success');
        return { status: 'ok', latencyMs: ms, message: summary };
    } catch (err) {
        toast(`通知器自检失败：${err.message}`, 'error');
        return { status: 'err', message: err.code || err.message };
    }
}
