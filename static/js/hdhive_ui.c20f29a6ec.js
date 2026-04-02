/* HDHive UI enhancements (accounts table + random daily schedule + advanced settings)
 * - Accounts managed via list (no JSON textarea)
 * - Password never echoed
 * - Daily check-in schedule defaults to "random time within a window"
 * - Advanced settings are only visible in ?advanced=1
 */

(function () {
    'use strict';

    const HDHiveUI = {
        _bound: false,
        _editingUsername: null,
        _advanced: false,

        init(config) {
            try {
                this._advanced = (new URLSearchParams(location.search).get('advanced') === '1');
            } catch (e) {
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
            if (!ConfigPage.currentData) ConfigPage.currentData = {};
            if (!ConfigPage.currentData.hdhive) ConfigPage.currentData.hdhive = {};
            const g = ConfigPage.currentData.hdhive;
            if (!Array.isArray(g.hdhive_accounts)) g.hdhive_accounts = [];
        },

        _bindOnce() {
            if (this._bound) return;
            this._bound = true;

            // Close modal by clicking backdrop
            const modal = document.getElementById('hdhiveAccountModal');
            if (modal) {
                modal.addEventListener('click', (e) => {
                    if (e.target === modal) this.closeAccountModal();
                });
            }

            // Random window inputs
            const ws = document.getElementById('hdhive_checkin_random_window_start');
            const we = document.getElementById('hdhive_checkin_random_window_end');
            const mode = document.getElementById('hdhive_checkin_schedule_mode');

            const validateWindow = () => {
                const s = (ws?.value || '').trim();
                const e = (we?.value || '').trim();
                const ok = this._isValidWindow(s, e);
                if (ws) ws.classList.toggle('input-error', !ok);
                if (we) we.classList.toggle('input-error', !ok);
                if (!ok) {
                    if (window.showToast) {
                        showToast('随机时间窗口不合法：开始时间必须早于结束时间（例如 08:00-22:00）。', 'warning');
                    }
                }
                return ok;
            };

            const onWindowChange = () => {
                // keep schedule mode pinned to random
                if (mode) mode.value = 'random';
                validateWindow();

                // push into currentData (so Save works)
                if (typeof window.updateCurrentData === 'function') {
                    if (mode) updateCurrentData('hdhive_checkin_schedule_mode');
                    if (ws) updateCurrentData('hdhive_checkin_random_window_start');
                    if (we) updateCurrentData('hdhive_checkin_random_window_end');
                }

                // UI hint
                const next = document.getElementById('hdhiveRandomNextRun');
                if (next) next.textContent = '下一次运行：保存后由 Worker 重新生成';
            };

            [ws, we].forEach(el => {
                if (!el) return;
                el.addEventListener('change', onWindowChange);
                el.addEventListener('input', onWindowChange);
            });

            // ActionId override validation (advanced)
            const aid = document.getElementById('hdhive_checkin_action_id_override');
            if (aid) {
                const validate = () => {
                    const v = (aid.value || '').trim();
                    if (!v) {
                        aid.classList.remove('input-error');
                        return;
                    }
                    const ok = /^[0-9a-fA-F]{40}$/.test(v);
                    if (!ok) {
                        aid.classList.add('input-error');
                        if (window.showToast) showToast('ActionId Override 看起来不对：需要 40 位 hex（0-9a-f）', 'warning');
                    } else {
                        aid.classList.remove('input-error');
                    }
                };
                aid.addEventListener('blur', validate);
            }

            const lid = document.getElementById('hdhive_login_action_id_override');
            if (lid) {
                const validate = () => {
                    const v = (lid.value || '').trim();
                    if (!v) {
                        lid.classList.remove('input-error');
                        return;
                    }
                    const ok = /^[0-9a-fA-F]{40}$/.test(v);
                    if (!ok) {
                        lid.classList.add('input-error');
                        if (window.showToast) showToast('登录 ActionId Override 看起来不对：需要 40 位 hex（0-9a-f）', 'warning');
                    } else {
                        lid.classList.remove('input-error');
                    }
                };
                lid.addEventListener('blur', validate);
            }
        },

        _syncAdvancedVisibility() {
            const box = document.getElementById('hdhiveAdvancedBox');
            if (box) box.style.display = this._advanced ? '' : 'none';
        },

        // ---------------- Random schedule ----------------
        initRandomScheduleFromConfig() {
            const g = ConfigPage.currentData?.hdhive || {};

            const mode = document.getElementById('hdhive_checkin_schedule_mode');
            const ws = document.getElementById('hdhive_checkin_random_window_start');
            const we = document.getElementById('hdhive_checkin_random_window_end');

            if (mode) mode.value = 'random';

            const s = (g.checkin_random_window_start || '08:00').toString().trim();
            const e = (g.checkin_random_window_end || '22:00').toString().trim();
            if (ws) ws.value = s || '08:00';
            if (we) we.value = e || '22:00';

            // push into currentData (ensure save has these fields)
            if (typeof window.updateCurrentData === 'function') {
                if (mode) updateCurrentData('hdhive_checkin_schedule_mode');
                if (ws) updateCurrentData('hdhive_checkin_random_window_start');
                if (we) updateCurrentData('hdhive_checkin_random_window_end');
            }

            // Render next run from backend best-effort cache
            this.renderNextRun();

            // Validate window visual state
            const ok = this._isValidWindow(ws?.value || '', we?.value || '');
            if (ws) ws.classList.toggle('input-error', !ok);
            if (we) we.classList.toggle('input-error', !ok);
        },

        renderNextRun() {
            const g = ConfigPage.currentData?.hdhive || {};
            const el = document.getElementById('hdhiveRandomNextRun');
            if (!el) return;

            const next = (g.checkin_next_run_at || '').toString().trim();
            const day = (g.checkin_planned_for_date || '').toString().trim();

            if (next) {
                el.textContent = day ? (`下一次运行：${next}（计划日期：${day}）`) : (`下一次运行：${next}`);
            } else {
                el.textContent = '下一次运行：未生成（保存后由 Worker 计算）';
            }
        },

        _isValidWindow(startHHMM, endHHMM) {
            const s = (startHHMM || '').trim();
            const e = (endHHMM || '').trim();
            const m1 = s.match(/^(\d{1,2}):(\d{2})$/);
            const m2 = e.match(/^(\d{1,2}):(\d{2})$/);
            if (!m1 || !m2) return false;
            const sh = Math.min(23, Math.max(0, parseInt(m1[1], 10)));
            const sm = Math.min(59, Math.max(0, parseInt(m1[2], 10)));
            const eh = Math.min(23, Math.max(0, parseInt(m2[1], 10)));
            const em = Math.min(59, Math.max(0, parseInt(m2[2], 10)));
            const a = sh * 60 + sm;
            const b = eh * 60 + em;
            return a < b;
        },

        // ---------------- Accounts ----------------
        _getAccounts() {
            this._ensureHdhiveData();
            return (ConfigPage.currentData.hdhive.hdhive_accounts || []);
        },

        _setAccounts(list) {
            this._ensureHdhiveData();
            ConfigPage.currentData.hdhive.hdhive_accounts = list;
        },

        renderAccounts() {
            const tbody = document.getElementById('hdhiveAccountsTbody');
            if (!tbody) return;

            const accounts = this._getAccounts();
            if (!Array.isArray(accounts) || accounts.length === 0) {
                tbody.innerHTML = '<tr><td colspan="5" class="muted">暂无账号。可点击右上角「新增账号」。</td></tr>';
                return;
            }

            const rows = accounts.map((a) => {
                const username = (a.username || '').toString();
                const remark = (a.remark || '').toString();
                const hasPwd = (a.has_password === true) || Boolean((a.password || '').toString().trim());

                // If backend provides last_checkin fields, show them; otherwise show password saved status.
                let statusText = '—';
                let lastTs = '—';
                if (a.last_checkin && typeof a.last_checkin === 'object') {
                    const kind = (a.last_checkin.kind || '').toString();
                    const msg = (a.last_checkin.message || '').toString();
                    if (kind === 'success') statusText = '成功';
                    else if (kind === 'already') statusText = '已签到';
                    else if (kind === 'failed') statusText = '失败';
                    else statusText = msg ? msg : '—';
                    lastTs = (a.last_checkin.ts || '').toString() || '—';
                } else {
                    statusText = hasPwd ? '已保存' : '未保存';
                }

                const safeU = this._escapeHtml(username);
                const safeR = this._escapeHtml(remark);

                return `
<tr>
  <td data-label="备注/昵称">${safeR || '<span class=\"muted\">（无）</span>'}</td>
  <td data-label="用户名">${safeU}</td>
  <td data-label="状态">${this._renderStatusPill(statusText)}</td>
  <td data-label="上次签到">${this._escapeHtml(this._formatTs(lastTs))}</td>
  <td data-label="操作">
    <div class="row-actions">
      <button type="button" class="btn-mini btn-primary" data-action="hdhive-run-checkin-one" data-username="${this._escapeAttr(username)}">立即签到</button>
      <button type="button" class="btn-mini" data-action="hdhive-open-edit-account" data-username="${this._escapeAttr(username)}">编辑</button>
      <button type="button" class="btn-mini btn-danger" data-action="hdhive-delete-account" data-username="${this._escapeAttr(username)}">删除</button>
    </div>
  </td>
</tr>`;
            });

            tbody.innerHTML = rows.join('');
        },

        openAddAccount() {
            this._editingUsername = null;
            this._openAccountModal({ title: '新增账号', username: '', remark: '', password: '' });
        },

        openEditAccount(username) {
            const u = (username || '').toString();
            const acc = this._getAccounts().find(x => (x.username || '').toString() === u);
            if (!acc) {
                if (window.showToast) showToast('未找到要编辑的账号（可能已被删除）。', 'warning');
                this.renderAccounts();
                return;
            }
            this._editingUsername = u;
            this._openAccountModal({
                title: '编辑账号',
                username: u,
                remark: (acc.remark || '').toString(),
                password: ''
            });
        },

        _openAccountModal({ title, username, remark, password }) {
            const modal = document.getElementById('hdhiveAccountModal');
            if (!modal) {
                if (window.showToast) showToast('弹窗组件缺失：请刷新页面或检查前端资源是否加载成功。', 'error');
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
                uEl.disabled = (this._editingUsername !== null); // edit: lock username
            }
            if (pEl) pEl.value = password || '';
            if (rEl) rEl.value = remark || '';
            if (hint) { hint.style.display = 'none'; hint.textContent = ''; }

            modal.classList.add('show');
        },

        closeAccountModal() {
            const modal = document.getElementById('hdhiveAccountModal');
            if (modal) modal.classList.remove('show');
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
                if (!hint) {
                    if (window.showToast) showToast(msg, 'error');
                    return;
                }
                hint.style.display = '';
                hint.textContent = msg;
                hint.className = 'form-hint';
            };

            if (!username) {
                showHint('用户名不能为空。');
                return;
            }

            const accounts = this._getAccounts().slice();

            if (this._editingUsername === null) {
                // add
                if (!password) {
                    showHint('新增账号必须填写密码。');
                    return;
                }
                if (accounts.some(x => (x.username || '').toString() === username)) {
                    showHint('该用户名已存在，请勿重复添加。');
                    return;
                }

                accounts.push({ username, remark, password, has_password: true });
            } else {
                // edit
                const idx = accounts.findIndex(x => (x.username || '').toString() === this._editingUsername);
                if (idx < 0) {
                    showHint('未找到要编辑的账号（可能已被删除）。');
                    return;
                }

                const cur = Object.assign({}, accounts[idx]);
                cur.remark = remark;

                // password is optional on edit
                if (password) {
                    cur.password = password;
                    cur.has_password = true;
                } else {
                    // keep old password via backend merge (do not send password)
                    delete cur.password;
                }

                accounts[idx] = cur;
            }

            this._setAccounts(accounts);
            this.renderAccounts();
            this.closeAccountModal();

            if (window.showToast) showToast('已更新账号列表（别忘了点击右上角「保存更改」）。', 'success');
        },

        deleteAccount(username) {
            const u = (username || '').toString();
            if (!u) return;
            if (!confirm(`确定删除账号：${u} ？`)) return;

            const accounts = this._getAccounts().filter(x => (x.username || '').toString() !== u);
            this._setAccounts(accounts);
            this.renderAccounts();
            if (window.showToast) showToast('已删除账号（别忘了保存更改）。', 'success');
        },

        

        // ---------------- Immediate check-in (admin) ----------------
        async runCheckinAll(btnEl) {
            const btn = btnEl || null;
            try {
                if (btn) {
                    btn.disabled = true;
                    btn.dataset._oldText = btn.textContent;
                    btn.textContent = '签到中…';
                }

                // 使用 common.js 的统一 envelope 请求入口（PR1/PR2 后端已统一返回 envelope）。
                const data = await window.adminApi.hdhive.runCheckin({ scope: 'all' }, 20000);
                const results = Array.isArray(data && data.results) ? data.results : [];
                this._applyCheckinResults(results);

                const okN = results.filter(r => r && r.ok === true).length;
                const failN = results.filter(r => r && r.ok !== true).length;
                if (window.showToast) {
                    showToast(`已触发签到：成功 ${okN}，失败 ${failN}`, failN ? 'warning' : 'success');
                }
            } catch (e) {
                console.error('runCheckinAll error', e);
                if (window.showToast) showToast('立即签到失败：' + (window.snhErrorMessage ? snhErrorMessage(e) : (e && e.message ? e.message : '网络或服务异常')), 'error');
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
                const results = Array.isArray(data && data.results) ? data.results : [];
                this._applyCheckinResults(results);

                const r0 = results.find(r => r && String(r.username || '') === u);
                if (r0) {
                    let tip = '';
                    if (r0.ok === true) {
                        tip = (r0.kind === 'already') ? '已签到' : '签到成功';
                    } else {
                        tip = '失败：' + (r0.description || r0.message || '未知错误');
                    }
                    if (window.showToast) showToast(`账号 ${u}：${tip}`, r0.ok ? 'success' : 'error');
                } else {
                    if (window.showToast) showToast('签到已触发，但未拿到结果（请查看日志）。', 'warning');
                }
            } catch (e) {
                console.error('runCheckinOne error', e);
                if (window.showToast) showToast('立即签到失败：' + (window.snhErrorMessage ? snhErrorMessage(e) : (e && e.message ? e.message : '网络或服务异常')), 'error');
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
            const accounts = this._getAccounts().slice();
            const byU = new Map();
            for (const r of results) {
                const u = (r && r.username) ? String(r.username) : '';
                if (!u) continue;
                byU.set(u, r);
            }
            let changed = false;
            for (let i = 0; i < accounts.length; i++) {
                const u = String(accounts[i].username || '');
                if (!byU.has(u)) continue;
                const r = byU.get(u);
                accounts[i] = Object.assign({}, accounts[i], {
                    last_checkin: {
                        kind: String(r.kind || ''),
                        message: String(r.message || ''),
                        ts: String(r.ts || ''),
                        description: String(r.description || '')
                    }
                });
                changed = true;
            }
            if (changed) this._setAccounts(accounts);
            this.renderAccounts();
        },

        _renderStatusPill(statusText) {
            const t = (statusText || '').toString();
            let cls = 'pill-muted';
            if (t.includes('成功') || t.includes('已签到')) cls = 'pill-ok';
            else if (t.includes('失败')) cls = 'pill-bad';
            else if (t === '已保存') cls = 'pill-ok';
            return `<span class="status-pill ${cls}">${this._escapeHtml(t || '—')}</span>`;
        },

        _formatTs(ts) {
            const s = (ts || '').toString().trim();
            if (!s || s === '—') return '—';
            // ISO -> friendly: 2026-02-25T09:05:00 -> 2026-02-25 09:05:00
            return s.replace('T', ' ').replace(/\.\d+Z$/, 'Z');
        },

        // ---------------- Utils ----------------
        _escapeHtml(s) {
            return (s || '').toString()
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        },

        _escapeAttr(s) {
            return (s || '').toString().replace(/\\/g, '\\\\').replace(/'/g, "\\'");
        },
    };


    if (typeof window.registerActionHandlers === 'function') {
        window.registerActionHandlers({
            'hdhive-run-checkin-one': ({ dataset, element }) => HDHiveUI.runCheckinOne(dataset.username || '', element),
            'hdhive-open-edit-account': ({ dataset }) => HDHiveUI.openEditAccount(dataset.username || ''),
            'hdhive-delete-account': ({ dataset }) => HDHiveUI.deleteAccount(dataset.username || ''),
        });
    }

    window.HDHiveUI = HDHiveUI;


    // Hook from config.js (called after loadConfig)
    window.onConfigLoaded = function (config, status) {
        try {
            HDHiveUI.init(config);
        } catch (e) {
            console.error('HDHiveUI init error:', e);
            if (window.showToast) showToast('HDHive UI 初始化失败：请查看控制台错误并刷新页面重试。', 'error');
        }
    };
})();
