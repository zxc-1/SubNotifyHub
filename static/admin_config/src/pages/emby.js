import { Icons } from '../components/icons.js';
import { fieldInput } from '../components/fieldInput.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { fieldCheckbox } from '../components/fieldList.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';
import { testEmby } from '../api/tests.js';
import { toast } from '../components/toast.js';

export const id = 'emby';
export const name = 'Emby';

export function render() {
    const svc = state.services.emby || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="emby">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.emby}</span>
                    <div class="svc-panel-title">
                        <h2>Emby Server</h2>
                        <p>媒体库元数据 · 通知锚点</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" data-action="test-emby">
                        ${Icons.checkCircle}
                        测试连接
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">连接</span>
                    </div>
                    <div class="svc-grid-2">
                        ${fieldInput({
                            id: 'settings_emby_base_url',
                            label: 'Emby 地址',
                            placeholder: 'http://192.168.1.100:8096',
                            hint: '包含端口号；不要带末尾斜杠',
                            type: 'url',
                        })}
                        ${fieldSecret({
                            id: 'settings_emby_api_key',
                            label: 'API Key',
                            placeholder: '从 Emby Dashboard 生成',
                        })}
                    </div>
                </section>
                <details class="svc-section" open>
                    <summary>行为</summary>
                    <div class="svc-grid-2">
                        <div class="form-group">
                            <label class="form-label">封面图片等待</label>
                            ${fieldCheckbox({
                                id: 'settings_emby_wait_image',
                                label: '通知前等待 Emby 抓取封面',
                            })}
                        </div>
                        ${fieldInput({
                            id: 'settings_emby_wait_image_max',
                            label: '最大等待时间（秒）',
                            type: 'number',
                            min: 1, max: 60,
                            hint: '超时即放弃等待，直接发出通知',
                        })}
                    </div>
                </details>
            </div>
        </article>
    `;
}

export async function onTest() {
    const url = (document.getElementById('settings_emby_base_url')?.value || '').trim().replace(/\/$/, '');
    const key = (document.getElementById('settings_emby_api_key')?.value || '').trim();
    if (!url || !key) {
        toast('请先填写 Emby 地址和 API Key', 'warning');
        return { status: 'idle' };
    }
    const t0 = performance.now();
    try {
        const data = await testEmby({ url, key });
        const ms = performance.now() - t0;
        const sn = (data && data.server && data.server.server_name) || '';
        toast(`Emby 连接成功${sn ? ' · ' + sn : ''}`, 'success');
        return { status: 'ok', latencyMs: ms, message: sn };
    } catch (err) {
        toast(`Emby 连接失败：${err.message}`, 'error');
        return { status: 'err', message: err.code || err.message };
    }
}
