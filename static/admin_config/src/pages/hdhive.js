// HDHive 页面：账号 CRUD + 随机签到窗口校验 + 立即签到 + 高级排障字段。
//
// 历史：这块逻辑过去放在 static/js/hdhive_ui.js（IIFE，挂 window.HDHiveUI 全局），
// 通过 admin_config.html 的额外 <script> 加载，再借 window.ConfigPage / window.adminApi
// / window.showToast 等 shim 跟新 SPA 通信。本文件把它整体迁进 admin_config 模块系统：
//   - 渲染 panel + 渲染账号弹窗 modal（保留所有原 DOM ID，common.js 委托不受影响）
//   - 通过 components/modal.js 的 openModal/closeModal 真正驱动 modal 显隐
//     （旧脚本用 `.show` 类，但 admin_config CSS 走的是 `.open`，等于一直没生效）
//   - mount(workspace) 在 boot 阶段注册 action handlers + 暴露 window.HDHiveUI
//     兼容 common.js handleDeclarativeAction 里 hdhive-* 的 switch 分支。
//
// 仍依赖的全局：
//   - window.ConfigPage / window.updateCurrentData：SPA 通过 dataLayer.installCompatGlobals 提供
//   - window.adminApi.hdhive.runCheckin：static/js/admin-api.js 提供
//   - window.confirmModal / window.showToast / window.snhErrorMessage：dataLayer 提供
//   - window.registerActionHandlers：static/js/common.js 提供

import { Icons } from '../components/icons.js';
import { fieldInput } from '../components/fieldInput.js';
import { fieldSecret } from '../components/fieldSecret.js';
import { fieldCheckbox } from '../components/fieldList.js';
import { fieldSelect } from '../components/fieldSegment.js';
import { renderStatusPill } from '../components/statusPill.js';
import { openModal, closeModal } from '../components/modal.js';
import { state } from '../store/state.js';

export const id = 'hdhive';
export const name = 'HDHive';

// ============================================================
// 渲染：panel + account modal
// ============================================================

export function render() {
    const svc = state.services.hdhive || { status: 'idle' };
    return `
        <article class="svc-panel" data-panel="hdhive">
            <header class="svc-panel-head">
                <div class="svc-panel-titlewrap">
                    <span class="svc-panel-icon">${Icons.hive}</span>
                    <div class="svc-panel-title">
                        <h2>HDHive</h2>
                        <p>影视聚合 · 账号管理 · 自动签到</p>
                    </div>
                </div>
                <div class="svc-panel-actions">
                    <span data-status-pill>${renderStatusPill(svc)}</span>
                    <button class="btn btn-secondary" type="button" data-action="hdhive-run-checkin-all">
                        ${Icons.play}
                        全部立即签到
                    </button>
                    <button class="btn btn-primary" type="button" data-action="hdhive-open-add-account">
                        ${Icons.plus}
                        新增账号
                    </button>
                </div>
            </header>
            <div class="svc-panel-body">
                <section class="svc-section">
                    <div class="svc-section-head">
                        <span class="svc-section-title">账号</span>
                        <span class="svc-section-meta">密码不会回显；编辑时留空表示保持原密码</span>
                    </div>
                    <div id="hdhiveAccountsGrid" class="hdhive-acc-grid" aria-label="HDHive 账号列表">
                        <div class="hdhive-empty">加载中...</div>
                    </div>
                    <!-- 兼容兜底：保留 tbody，旧调用点（含 e2e）若仍按 table 取数则降级渲染 -->
                    <table hidden aria-hidden="true" class="accounts-table">
                        <tbody id="hdhiveAccountsTbody"></tbody>
                    </table>
                </section>

                <details class="svc-section" open>
                    <summary>自动签到</summary>
                    <div class="form-check-group">
                        ${fieldCheckbox({
                            id: 'hdhive_checkin_enabled',
                            label: '启用每日自动签到（Worker）',
                        })}
                    </div>
                    ${fieldSelect({
                        id: 'hdhive_checkin_schedule_mode',
                        label: '签到调度方式',
                        options: [
                            { value: 'random', label: '随机窗口（推荐）' },
                            { value: 'cron',   label: 'Cron 表达式' },
                        ],
                        hint: '推荐使用随机窗口；Cron 适合已有固定调度体系的部署',
                    })}
                    <div class="form-group" id="hdhiveRandomWindowGroup">
                        <label class="form-label">自动签到时间（随机）</label>
                        <div class="form-hint">每天在下方时间段内随机执行 1 次签到</div>
                        <div style="display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-top: 6px;">
                            <span class="muted">每天在</span>
                            <input type="time" id="hdhive_checkin_random_window_start" class="form-input" style="max-width: 140px;" value="08:00">
                            <span class="muted">到</span>
                            <input type="time" id="hdhive_checkin_random_window_end" class="form-input" style="max-width: 140px;" value="22:00">
                            <span class="muted">之间随机安排 1 次</span>
                        </div>
                        <div class="form-hint" id="hdhiveRandomNextRun" style="margin-top: 6px;">下一次运行：未生成（保存后由 Worker 计算）</div>
                    </div>
                    <div id="hdhiveCronGroup" hidden>
                        ${fieldInput({
                            id: 'hdhive_checkin_cron',
                            label: 'Cron 表达式',
                            placeholder: '例如：0 9 * * *',
                            hint: '使用标准 5 段 Cron 表达式（分 时 日 月 周）',
                        })}
                    </div>
                </details>

                <div id="hdhiveAdvancedBox" style="display:none;">
                    <details class="svc-section" open>
                        <summary>高级（排障用）</summary>
                        <div class="form-hint" style="margin-bottom: 10px;">
                            仅在 URL 加 <code>?advanced=1</code> 时显示。普通使用不需要改这里。
                        </div>
                        <div class="form-check-group">
                            ${fieldCheckbox({
                                id: 'hdhive_login_discovery_enabled',
                                label: '启用登录动作 ID 自动发现（推荐）',
                            })}
                        </div>
                        <div class="svc-grid-2">
                            ${fieldInput({
                                id: 'hdhive_login_action_id_override',
                                label: '登录 ActionId Override（40 位 hex）',
                                placeholder: '留空=自动发现/内置常量',
                            })}
                            ${fieldInput({
                                id: 'hdhive_login_discovery_ttl_sec',
                                label: '登录动作 ID 缓存 TTL（秒）',
                                type: 'number',
                                placeholder: '默认 2592000（30 天）',
                            })}
                        </div>
                        <div class="form-check-group">
                            ${fieldCheckbox({
                                id: 'hdhive_checkin_discovery_enabled',
                                label: '启用签到动作 ID 自动发现（推荐）',
                            })}
                        </div>
                        <div class="svc-grid-2">
                            ${fieldInput({
                                id: 'hdhive_checkin_action_id_override',
                                label: '签到 ActionId Override（40 位 hex）',
                                placeholder: '留空=自动发现/内置常量',
                            })}
                            ${fieldInput({
                                id: 'hdhive_checkin_discovery_ttl_sec',
                                label: '自动发现缓存 TTL（秒）',
                                type: 'number',
                                placeholder: '默认 2592000（30 天）',
                            })}
                        </div>
                    </details>
                </div>
            </div>
        </article>
    `;
}

export function renderAccountModal() {
    return `
        <div id="hdhiveAccountModal" class="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="hdhiveAccountModalTitle">
            <div class="modal modal-md">
                <div class="modal-header">
                    <h3 id="hdhiveAccountModalTitle">新增账号</h3>
                    <button class="modal-close" type="button" aria-label="关闭" data-action="hdhive-close-account-modal">×</button>
                </div>
                <div class="modal-body">
                    <div class="form-group">
                        <label class="form-label" for="hdhiveAccountUsername">用户名</label>
                        <input type="text" id="hdhiveAccountUsername" class="form-input" placeholder="用户名/邮箱" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false">
                    </div>
                    ${fieldSecret({
                        id: 'hdhiveAccountPassword',
                        label: '密码',
                        placeholder: '新增必填；编辑时留空=不改密码',
                        hint: '密码不会回显；编辑时不填密码表示保持原密码不变',
                    })}
                    <div class="form-group">
                        <label class="form-label" for="hdhiveAccountRemark">备注/昵称（可选）</label>
                        <input type="text" id="hdhiveAccountRemark" class="form-input" placeholder="例如：主号" autocomplete="off">
                    </div>
                    <div class="form-hint" id="hdhiveAccountModalHint" style="display:none;"></div>
                </div>
                <div class="modal-footer">
                    <button class="btn btn-secondary" type="button" data-action="hdhive-close-account-modal">取消</button>
                    <button class="btn btn-primary" type="button" data-action="hdhive-save-account-modal">保存</button>
                </div>
            </div>
        </div>
    `;
}

// ============================================================
// HDHiveUI：账号 CRUD + 签到 + 随机窗口校验
// ============================================================

const escapeHtml = (s) => (s || '').toString()
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

const escapeAttr = (s) => (s || '').toString().replace(/\\/g, '\\\\').replace(/'/g, "\\'");

function _toast(msg, type = 'info') {
    if (typeof window.showToast === 'function') window.showToast(msg, type);
}

function _isValidWindow(startHHMM, endHHMM) {
    const s = (startHHMM || '').trim();
    const e = (endHHMM || '').trim();
    const m1 = s.match(/^(\d{1,2}):(\d{2})$/);
    const m2 = e.match(/^(\d{1,2}):(\d{2})$/);
    if (!m1 || !m2) return false;
    const sh = Math.min(23, Math.max(0, parseInt(m1[1], 10)));
    const sm = Math.min(59, Math.max(0, parseInt(m1[2], 10)));
    const eh = Math.min(23, Math.max(0, parseInt(m2[1], 10)));
    const em = Math.min(59, Math.max(0, parseInt(m2[2], 10)));
    return (sh * 60 + sm) < (eh * 60 + em);
}

function _formatTs(ts) {
    const s = (ts || '').toString().trim();
    if (!s || s === '—') return '—';
    return s.replace('T', ' ').replace(/\.\d+Z$/, 'Z');
}

function _getOriginalAccounts() {
    const fromState = state.originalData?.hdhive?.hdhive_accounts;
    if (Array.isArray(fromState)) return fromState;
    const fromCompat = window.ConfigPage?.originalData?.hdhive?.hdhive_accounts;
    return Array.isArray(fromCompat) ? fromCompat : [];
}

function _isPersistedAccount(username) {
    const u = (username || '').toString();
    if (!u) return false;
    return _getOriginalAccounts().some((a) => (a?.username || '').toString() === u);
}

function _normalizeScheduleMode(value) {
    return (value || '').toString().trim() === 'cron' ? 'cron' : 'random';
}

function _refreshCompatState() {
    if (typeof window.syncWindowConfigPage === 'function') {
        window.syncWindowConfigPage();
    }
    if (typeof window.refreshDirtyUI === 'function') {
        window.refreshDirtyUI();
    }
}

function _syncScheduleModeVisibility(value) {
    const mode = _normalizeScheduleMode(value);
    const modeEl = document.getElementById('hdhive_checkin_schedule_mode');
    const randomGroup = document.getElementById('hdhiveRandomWindowGroup');
    const cronGroup = document.getElementById('hdhiveCronGroup');
    if (modeEl) modeEl.value = mode;
    if (randomGroup) randomGroup.hidden = (mode === 'cron');
    if (cronGroup) cronGroup.hidden = (mode !== 'cron');
}

const HDHiveUI = {
    _bound: false,
    _editingUsername: null,
    _advanced: false,

    init() {
        try {
            this._advanced = (new URLSearchParams(location.search).get('advanced') === '1');
        } catch {
            this._advanced = false;
        }
        this._ensureHdhiveData();
        this._bindOnce();
        this.renderAccounts();
        this.initRandomScheduleFromConfig();
        this._syncAdvancedVisibility();
    },

    _ensureHdhiveData() {
        if (!window.ConfigPage) return;
        if (!window.ConfigPage.currentData) window.ConfigPage.currentData = {};
        if (!window.ConfigPage.currentData.hdhive) window.ConfigPage.currentData.hdhive = {};
        const g = window.ConfigPage.currentData.hdhive;
        if (!Array.isArray(g.hdhive_accounts)) g.hdhive_accounts = [];
    },

    _bindOnce() {
        if (this._bound) return;
        this._bound = true;

        // 随机窗口实时校验 + 同步到 currentData
        const ws = document.getElementById('hdhive_checkin_random_window_start');
        const we = document.getElementById('hdhive_checkin_random_window_end');
        const mode = document.getElementById('hdhive_checkin_schedule_mode');

        const validateWindow = () => {
            const s = (ws?.value || '').trim();
            const e = (we?.value || '').trim();
            const ok = _isValidWindow(s, e);
            if (ws) ws.classList.toggle('input-error', !ok);
            if (we) we.classList.toggle('input-error', !ok);
            if (!ok) _toast('随机时间窗口不合法：开始时间必须早于结束时间（例如 08:00-22:00）。', 'warning');
            return ok;
        };

        const onWindowChange = () => {
            if (mode) mode.value = 'random';
            _syncScheduleModeVisibility('random');
            validateWindow();
            if (typeof window.updateCurrentData === 'function') {
                if (mode) window.updateCurrentData('hdhive_checkin_schedule_mode');
                if (ws) window.updateCurrentData('hdhive_checkin_random_window_start');
                if (we) window.updateCurrentData('hdhive_checkin_random_window_end');
            }
            const next = document.getElementById('hdhiveRandomNextRun');
            if (next) next.textContent = '下一次运行：保存后由 Worker 重新生成';
        };

        [ws, we].forEach(el => {
            if (!el) return;
            el.addEventListener('change', onWindowChange);
            el.addEventListener('input', onWindowChange);
        });

        if (mode) {
            mode.addEventListener('change', () => {
                _syncScheduleModeVisibility(mode.value);
                if (typeof window.updateCurrentData === 'function') {
                    window.updateCurrentData('hdhive_checkin_schedule_mode');
                }
            });
        }

        // ActionId override 校验（高级）
        const validateHex40 = (el, label) => () => {
            const v = (el.value || '').trim();
            if (!v) { el.classList.remove('input-error'); return; }
            const ok = /^[0-9a-fA-F]{40}$/.test(v);
            if (!ok) {
                el.classList.add('input-error');
                _toast(`${label} 看起来不对：需要 40 位 hex（0-9a-f）`, 'warning');
            } else {
                el.classList.remove('input-error');
            }
        };
        const aid = document.getElementById('hdhive_checkin_action_id_override');
        if (aid) aid.addEventListener('blur', validateHex40(aid, 'ActionId Override'));
        const lid = document.getElementById('hdhive_login_action_id_override');
        if (lid) lid.addEventListener('blur', validateHex40(lid, '登录 ActionId Override'));
    },

    _syncAdvancedVisibility() {
        const box = document.getElementById('hdhiveAdvancedBox');
        if (box) box.style.display = this._advanced ? '' : 'none';
    },

    // ---------------- Random schedule ----------------
    initRandomScheduleFromConfig() {
        const g = window.ConfigPage?.currentData?.hdhive || {};
        const mode = document.getElementById('hdhive_checkin_schedule_mode');
        const ws = document.getElementById('hdhive_checkin_random_window_start');
        const we = document.getElementById('hdhive_checkin_random_window_end');

        const selectedMode = _normalizeScheduleMode(g.checkin_schedule_mode || 'random');
        if (mode) mode.value = selectedMode;
        _syncScheduleModeVisibility(selectedMode);
        const s = (g.checkin_random_window_start || '08:00').toString().trim();
        const e = (g.checkin_random_window_end || '22:00').toString().trim();
        if (ws) ws.value = s || '08:00';
        if (we) we.value = e || '22:00';

        if (typeof window.updateCurrentData === 'function') {
            if (mode) window.updateCurrentData('hdhive_checkin_schedule_mode');
            if (ws) window.updateCurrentData('hdhive_checkin_random_window_start');
            if (we) window.updateCurrentData('hdhive_checkin_random_window_end');
        }

        this.renderNextRun();

        const ok = _isValidWindow(ws?.value || '', we?.value || '');
        if (ws) ws.classList.toggle('input-error', !ok);
        if (we) we.classList.toggle('input-error', !ok);
    },

    renderNextRun() {
        const g = window.ConfigPage?.currentData?.hdhive || {};
        const el = document.getElementById('hdhiveRandomNextRun');
        if (!el) return;
        const next = (g.checkin_next_run_at || '').toString().trim();
        const day = (g.checkin_planned_for_date || '').toString().trim();
        if (next) {
            el.textContent = day ? `下一次运行：${next}（计划日期：${day}）` : `下一次运行：${next}`;
        } else {
            el.textContent = '下一次运行：未生成（保存后由 Worker 计算）';
        }
    },

    // ---------------- Accounts ----------------
    _getAccounts() {
        this._ensureHdhiveData();
        return (window.ConfigPage?.currentData?.hdhive?.hdhive_accounts || []);
    },

    _setAccounts(list) {
        this._ensureHdhiveData();
        window.ConfigPage.currentData.hdhive.hdhive_accounts = list;
        _refreshCompatState();
    },

    renderAccounts() {
        const tbody = document.getElementById('hdhiveAccountsTbody');
        const grid = document.getElementById('hdhiveAccountsGrid');
        const accounts = this._getAccounts();
        const isEmpty = !Array.isArray(accounts) || accounts.length === 0;

        if (grid) {
            grid.innerHTML = isEmpty
                ? `<div class="hdhive-empty">暂无账号。可点击右上角「新增账号」。</div>`
                : accounts.map((a) => this._renderAccountCard(a)).join('');
            return;
        }
        if (!tbody) return;
        tbody.innerHTML = isEmpty
            ? '<tr><td colspan="5" class="muted">暂无账号。可点击右上角「新增账号」。</td></tr>'
            : accounts.map((a) => this._renderAccountRow(a)).join('');
    },

    _accountStatus(a) {
        if (!_isPersistedAccount(a?.username || '')) {
            return { cls: 'idle', label: '待保存' };
        }
        const hasPwd = (a.has_password === true) || Boolean((a.password || '').toString().trim());
        if (a.last_checkin && typeof a.last_checkin === 'object') {
            const kind = (a.last_checkin.kind || '').toString();
            const message = (a.last_checkin.message || '').toString();
            const ts = (a.last_checkin.ts || '').toString();
            if (kind === 'success') return { cls: 'ok',   label: '签到成功',   ts };
            if (kind === 'already') return { cls: 'ok',   label: '今日已签到', ts };
            if (kind === 'failed')  return { cls: 'err',  label: '签到失败',   ts, message };
            return { cls: 'idle', label: message || '未运行', ts };
        }
        return { cls: hasPwd ? 'ok' : 'idle', label: hasPwd ? '已就绪' : '未保存' };
    },

    _renderAccountCard(a) {
        const username = (a.username || '').toString();
        const remark = (a.remark || '').toString();
        const status = this._accountStatus(a);
        const safeU = escapeHtml(username);
        const safeR = escapeHtml(remark);
        const tsLabel = status.ts ? _formatTs(status.ts) : '';
        const subtitle = remark ? safeR : '<span class="hdhive-acc-subtitle-empty">未填备注</span>';
        const canRunCheckin = _isPersistedAccount(username);
        const meta = status.message
            ? `<span class="hdhive-acc-meta-msg">${escapeHtml(status.message)}</span>`
            : (tsLabel ? `<span class="hdhive-acc-meta-ts">上次：${escapeHtml(tsLabel)}</span>` : (canRunCheckin ? '' : '<span class="hdhive-acc-meta-ts">保存后可立即签到</span>'));
        const runButton = canRunCheckin
            ? `<button type="button" class="btn-mini btn-primary" data-action="hdhive-run-checkin-one" data-username="${escapeAttr(username)}">立即签到</button>`
            : '<button type="button" class="btn-mini btn-primary" disabled title="请先保存配置">保存后可签到</button>';
        return `
<article class="hdhive-acc" data-username="${escapeAttr(username)}">
  <header class="hdhive-acc-head">
    <span class="hdhive-acc-avatar" aria-hidden="true">${escapeHtml((username || '?').slice(0, 1).toUpperCase())}</span>
    <div class="hdhive-acc-id">
      <span class="hdhive-acc-name">${safeU}</span>
      <span class="hdhive-acc-subtitle">${subtitle}</span>
    </div>
    <span class="status-pill ${status.cls}">${escapeHtml(status.label)}</span>
  </header>
  <div class="hdhive-acc-meta">${meta}</div>
  <footer class="hdhive-acc-actions">
    ${runButton}
    <button type="button" class="btn-mini" data-action="hdhive-open-edit-account" data-username="${escapeAttr(username)}">编辑</button>
    <button type="button" class="btn-mini btn-danger" data-action="hdhive-delete-account" data-username="${escapeAttr(username)}">删除</button>
  </footer>
</article>`;
    },

    _renderAccountRow(a) {
        const username = (a.username || '').toString();
        const remark = (a.remark || '').toString();
        const status = this._accountStatus(a);
        const safeU = escapeHtml(username);
        const safeR = escapeHtml(remark);
        const ts = status.ts ? _formatTs(status.ts) : '—';
        const canRunCheckin = _isPersistedAccount(username);
        const runButton = canRunCheckin
            ? `<button type="button" class="btn-mini btn-primary" data-action="hdhive-run-checkin-one" data-username="${escapeAttr(username)}">立即签到</button>`
            : '<button type="button" class="btn-mini btn-primary" disabled title="请先保存配置">保存后可签到</button>';
        return `
<tr>
  <td data-label="备注/昵称">${safeR || '<span class="muted">（无）</span>'}</td>
  <td data-label="用户名">${safeU}</td>
  <td data-label="状态"><span class="status-pill ${status.cls}">${escapeHtml(status.label)}</span></td>
  <td data-label="上次签到">${escapeHtml(ts)}</td>
  <td data-label="操作">
    <div class="row-actions">
      ${runButton}
      <button type="button" class="btn-mini" data-action="hdhive-open-edit-account" data-username="${escapeAttr(username)}">编辑</button>
      <button type="button" class="btn-mini btn-danger" data-action="hdhive-delete-account" data-username="${escapeAttr(username)}">删除</button>
    </div>
  </td>
</tr>`;
    },

    openAddAccount() {
        this._editingUsername = null;
        this._openAccountModal({ title: '新增账号', username: '', remark: '', password: '' });
    },

    openEditAccount(username) {
        const u = (username || '').toString();
        const acc = this._getAccounts().find(x => (x.username || '').toString() === u);
        if (!acc) {
            _toast('未找到要编辑的账号（可能已被删除）。', 'warning');
            this.renderAccounts();
            return;
        }
        this._editingUsername = u;
        this._openAccountModal({
            title: '编辑账号',
            username: u,
            remark: (acc.remark || '').toString(),
            password: '',
        });
    },

    _openAccountModal({ title, username, remark, password }) {
        const modal = document.getElementById('hdhiveAccountModal');
        if (!modal) {
            _toast('弹窗组件缺失：请刷新页面或检查前端资源是否加载成功。', 'error');
            return;
        }
        const titleEl = document.getElementById('hdhiveAccountModalTitle');
        const uEl = document.getElementById('hdhiveAccountUsername');
        const pEl = document.getElementById('hdhiveAccountPassword');
        const rEl = document.getElementById('hdhiveAccountRemark');
        const hint = document.getElementById('hdhiveAccountModalHint');

        if (titleEl) titleEl.textContent = title || '账号';
        if (uEl) {
            uEl.value = username || '';
            uEl.disabled = (this._editingUsername !== null);
        }
        if (pEl) pEl.value = password || '';
        if (rEl) rEl.value = remark || '';
        if (hint) { hint.style.display = 'none'; hint.textContent = ''; }

        // 用 admin_config 标准 modal 控制方法（CSS 走 .open，旧脚本用 .show 等于一直没生效）
        openModal('hdhiveAccountModal');
        setTimeout(() => uEl?.focus(), 50);
    },

    closeAccountModal() {
        closeModal('hdhiveAccountModal');
    },

    saveAccountModal() {
        const uEl = document.getElementById('hdhiveAccountUsername');
        const pEl = document.getElementById('hdhiveAccountPassword');
        const rEl = document.getElementById('hdhiveAccountRemark');
        const hint = document.getElementById('hdhiveAccountModalHint');

        const username = (uEl?.value || '').trim();
        const password = (pEl?.value || '').trim();
        const remark = (rEl?.value || '').trim();

        const showHint = (msg) => {
            if (!hint) { _toast(msg, 'error'); return; }
            hint.style.display = '';
            hint.textContent = msg;
            hint.className = 'form-hint';
        };

        if (!username) { showHint('用户名不能为空。'); return; }

        const accounts = this._getAccounts().slice();
        if (this._editingUsername === null) {
            if (!password) { showHint('新增账号必须填写密码。'); return; }
            if (accounts.some(x => (x.username || '').toString() === username)) {
                showHint('该用户名已存在，请勿重复添加。');
                return;
            }
            accounts.push({ username, remark, password, has_password: true });
        } else {
            const idx = accounts.findIndex(x => (x.username || '').toString() === this._editingUsername);
            if (idx < 0) { showHint('未找到要编辑的账号（可能已被删除）。'); return; }
            const cur = Object.assign({}, accounts[idx]);
            cur.remark = remark;
            if (password) {
                cur.password = password;
                cur.has_password = true;
            } else {
                delete cur.password;
            }
            accounts[idx] = cur;
        }

        this._setAccounts(accounts);
        this.renderAccounts();
        this.closeAccountModal();
        _toast('已更新账号列表（别忘了点击右上角「保存更改」）。', 'success');
    },

    async deleteAccount(username) {
        const u = (username || '').toString();
        if (!u) return;
        // 主入口 dataLayer.installCompatGlobals 已暴露 confirmModal
        const ask = (typeof window.confirmModal === 'function')
            ? window.confirmModal({
                title: '删除 HDHive 账号',
                message: `确定删除账号：${u} ？删除后该账号将不再参与签到，且无法恢复。`,
                okText: '删除',
                cancelText: '取消',
                danger: true,
            })
            : Promise.resolve(window.confirm(`确定删除账号：${u} ？`));
        if (!(await ask)) return;

        const accounts = this._getAccounts().filter(x => (x.username || '').toString() !== u);
        this._setAccounts(accounts);
        this.renderAccounts();
        _toast('已删除账号（别忘了保存更改）。', 'success');
    },

    // ---------------- Immediate check-in ----------------
    async runCheckinAll(btnEl) {
        const btn = btnEl || null;
        try {
            if (btn) {
                btn.disabled = true;
                btn.dataset._oldText = btn.textContent;
                btn.textContent = '签到中…';
            }
            const data = await window.adminApi.hdhive.runCheckin({ scope: 'all' }, 20000);
            const results = Array.isArray(data?.results) ? data.results : [];
            this._applyCheckinResults(results);

            const okN = results.filter(r => r && r.ok === true).length;
            const failN = results.filter(r => r && r.ok !== true).length;
            _toast(`已触发签到：成功 ${okN}，失败 ${failN}`, failN ? 'warning' : 'success');
        } catch (e) {
            console.error('runCheckinAll error', e);
            const msg = (typeof window.snhErrorMessage === 'function')
                ? window.snhErrorMessage(e)
                : (e?.message || '网络或服务异常');
            _toast(`立即签到失败：${msg}`, 'error');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = btn.dataset._oldText || '全部立即签到';
            }
        }
    },

    async runCheckinOne(username, btnEl) {
        const u = (username || '').toString().trim();
        if (!u) return;
        const btn = btnEl || null;
        try {
            if (btn) {
                btn.disabled = true;
                btn.dataset._oldText = btn.textContent;
                btn.textContent = '签到中…';
            }
            const data = await window.adminApi.hdhive.runCheckin({ username: u }, 20000);
            const results = Array.isArray(data?.results) ? data.results : [];
            this._applyCheckinResults(results);

            const r0 = results.find(r => r && String(r.username || '') === u);
            if (r0) {
                let tip;
                if (r0.ok === true) {
                    tip = (r0.kind === 'already') ? '已签到' : '签到成功';
                } else {
                    tip = '失败：' + (r0.description || r0.message || '未知错误');
                }
                _toast(`账号 ${u}：${tip}`, r0.ok ? 'success' : 'error');
            } else {
                _toast('签到已触发，但未拿到结果（请查看日志）。', 'warning');
            }
        } catch (e) {
            console.error('runCheckinOne error', e);
            const msg = (typeof window.snhErrorMessage === 'function')
                ? window.snhErrorMessage(e)
                : (e?.message || '网络或服务异常');
            _toast(`立即签到失败：${msg}`, 'error');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = btn.dataset._oldText || '立即签到';
            }
        }
    },

    _applyCheckinResults(results) {
        if (!Array.isArray(results) || results.length === 0) {
            this.renderAccounts();
            return;
        }
        const accounts = this._getAccounts().map((item) => {
            const copy = Object.assign({}, item);
            if (copy.last_checkin && typeof copy.last_checkin === 'object') {
                copy.last_checkin = Object.assign({}, copy.last_checkin);
            }
            return copy;
        });
        const byU = new Map();
        for (const r of results) {
            const u = (r && r.username) ? String(r.username) : '';
            if (!u) continue;
            byU.set(u, r);
        }
        for (let i = 0; i < accounts.length; i++) {
            const u = String(accounts[i].username || '');
            if (!byU.has(u)) continue;
            const r = byU.get(u);
            accounts[i].last_checkin = {
                kind: String(r.kind || ''),
                message: String(r.message || ''),
                ts: String(r.ts || ''),
                description: String(r.description || ''),
            };
        }
        const hdhive = window.ConfigPage?.currentData?.hdhive;
        if (hdhive) {
            hdhive.hdhive_accounts = accounts;
        }
        this.renderAccounts();
    },
};

// ============================================================
// mount：挂到 window.HDHiveUI（兼容 common.js）+ 注册 action handlers
// ============================================================

let _mounted = false;

export function mount(_workspace) {
    if (_mounted) return;
    _mounted = true;

    // common.js 的 handleDeclarativeAction 通过 window.HDHiveUI.X() 调用
    // hdhive-open-add-account / hdhive-run-checkin-all / hdhive-close-account-modal /
    // hdhive-save-account-modal —— 必须暴露到全局
    window.HDHiveUI = HDHiveUI;

    // 三个带 dataset.username 参数的 action 走 registerActionHandlers 通道
    if (typeof window.registerActionHandlers === 'function') {
        window.registerActionHandlers({
            'hdhive-run-checkin-one': ({ dataset, element }) => HDHiveUI.runCheckinOne(dataset.username || '', element),
            'hdhive-open-edit-account': ({ dataset }) => HDHiveUI.openEditAccount(dataset.username || ''),
            'hdhive-delete-account':    ({ dataset }) => HDHiveUI.deleteAccount(dataset.username || ''),
        });
    }

    // 配置加载完成后由 dataLayer.loadConfig 调 window.onConfigLoaded —— 这里挂钩
    window.onConfigLoaded = function () {
        try {
            HDHiveUI.init();
        } catch (e) {
            console.error('HDHiveUI init error:', e);
            _toast('HDHive UI 初始化失败：请查看控制台错误并刷新页面重试。', 'error');
        }
    };
}
