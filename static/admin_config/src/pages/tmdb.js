import { Icons } from '../components/icons.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { renderStatusPill } from '../components/statusPill.js';
import { state } from '../store/state.js';

export const id = 'tmdb';
export const name = 'TMDB';

export function render() {
    const svc = state.services.tmdb || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="tmdb">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.tmdb}</span>
                    <div class="svc-panel-title">
                        <h2>TMDB</h2>
                        <p>The Movie Database · 影视元数据补全</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">凭证</span>
                        <span class="svc-section-meta">从 themoviedb.org → Settings → API 获取 v3 Auth Key</span>
                    </div>
                    ${fieldSecret({
                        id: 'settings_tmdb_api_key',
                        label: 'TMDB API Key',
                        placeholder: 'TMDB v3 API Key',
                        hint: '使用 v3 Auth Key（不是 Bearer Token）',
                    })}
                </section>
            </div>
        </article>
    `;
}
