
/* Crawler Admin UI (v2)
 * - Latest Content: poster feed (cover + title + quick deliver buttons)
 * - Subscriptions: table CRUD
 * - Tasks: table + retry
 * - Config: 2nd-level pill tabs + glass cards (save to crawler overrides json)
 */

const CRAWLER_DEFAULT_SECTIONS = [
  "亚洲有码原创","亚洲无码原创","国产原创","有码HD","无码HD","高清中文字幕","中文字幕","三级写真",
  "欧美无码","FC2HD","MGSHD","国产品牌","素人有码系列","VR视频区","4K原版",
  "主播精选","动漫原创","探花精选","韩国主播"
];

const CrawlerAPI = {
  // PR2/P6.5: 统一走 adminApi.http（标准 envelope）。
  // 说明：crawler 这类后台接口历史上会返回 {ok:false} 但 HTTP=200；
  // PR1 会把 ok=false 吸收为 success=false → adminApi/http 会抛错（含 trace_id），便于排查。
  async _get(url, timeoutMs = 12000) {
    return window.adminApi.http.get(url, timeoutMs);
  },
  async _post(url, body, timeoutMs = 15000) {
    return window.adminApi.http.post(url, body || {}, timeoutMs);
  },
  async _put(url, body, timeoutMs = 15000) {
    return window.adminApi.http.put(url, body || {}, timeoutMs);
  },
  async _patch(url, body, timeoutMs = 15000) {
    return window.adminApi.http.patch(url, body || {}, timeoutMs);
  },
  async _delete(url, timeoutMs = 15000) {
    return window.adminApi.http.delete(url, timeoutMs);
  },

  getStatus() { return this._get('/admin/crawler/status'); },
  getConfig() { return this._get('/admin/crawler/config.json'); },
  saveConfig(patch) { return this._post('/admin/crawler/config.json', patch); },

  // 立即插入一次 planner discover jobs（后端异步采集/入库）
  // NOTE: manual runs may legitimately take 30s+ on challenge-heavy sites.
  runOnce() { return this._post('/admin/crawler/run_once', {}, 130000); },

  // Step2 PR2: per-plan run + run history
  runPlanOnce(planId) { return this._post(`/admin/crawler/plans/${encodeURIComponent(planId)}/run_once`, {}, 130000); },
  listRuns(params={}) {
    const qs = new URLSearchParams(params);
    return this._get('/admin/crawler/runs?' + qs.toString());
  },
  getRun(runId) { return this._get('/admin/crawler/runs/' + encodeURIComponent(runId)); },
  listRunJobs(runId, params={}) {
    const qs = new URLSearchParams(params);
    return this._get(`/admin/crawler/runs/${encodeURIComponent(runId)}/jobs?` + qs.toString());
  },
  validateCron(expr) { return this._post('/admin/crawler/validate_cron', { expr }); },
  test115() { return this._post('/admin/crawler/test/115', {}); },
  testCD2(payload) { return this._post('/admin/crawler/test/cd2', payload || {}); },
  cleanup(body) { return this._post('/admin/crawler/cleanup', body || {}); },

  listSubscriptions(params={}) {
    const qs = new URLSearchParams(params);
    return this._get('/admin/crawler/subscriptions?' + qs.toString());
  },
  createSubscription(body) { return this._post('/admin/crawler/subscribe', body); },
  updateSubscription(id, body) { return this._patch('/admin/crawler/subscriptions/' + encodeURIComponent(id), body); },
  deleteSubscription(id) { return this._delete('/admin/crawler/subscriptions/' + encodeURIComponent(id)); },

  // PR3: subscription scans
  subscriptionScanStatus() { return this._get('/admin/crawler/subscriptions/scan_status'); },
  subscriptionScanNow() { return this._post('/admin/crawler/subscriptions/scan_now', {}); },
  subscriptionRunNow(subId) { return this._post('/admin/crawler/subscriptions/' + encodeURIComponent(subId) + '/run_now', {}); },
  listSubscriptionScans(params={}) {
    const qs = new URLSearchParams(params);
    return this._get('/admin/crawler/subscription_scans?' + qs.toString());
  },

  getMeta() { return this._get('/admin/crawler/meta'); },

  // Plans (Step2 PR1)
  listPlans() { return this._get('/admin/crawler/plans'); },
  createPlan(body) { return this._post('/admin/crawler/plans', body || {}); },
  updatePlan(id, patch) { return this._put('/admin/crawler/plans/' + encodeURIComponent(id), patch || {}); },
  deletePlan(id) { return this._delete('/admin/crawler/plans/' + encodeURIComponent(id)); },
  applyPlan(id) { return this._post('/admin/crawler/plans/' + encodeURIComponent(id) + '/apply', {}); },

  listItems(params={}) {
    const qs = new URLSearchParams(params);
    return this._get('/admin/crawler/items?' + qs.toString());
  },
  getItem(itemId) {
    return this._get('/admin/crawler/items/' + encodeURIComponent(itemId));
  },
  deliver(itemId, deliver_to, save_path) {
    return this._post('/admin/crawler/deliver/' + encodeURIComponent(itemId), { deliver_to, save_path });
  },

  listTasks(params={}) {
    const qs = new URLSearchParams(params);
    return this._get('/admin/crawler/tasks?' + qs.toString());
  },
  retryTask(taskId) { return this._post('/admin/crawler/tasks/' + encodeURIComponent(taskId) + '/retry', {}); },
  retryFailed() { return this._post('/admin/crawler/tasks/retry_failed', {}); },

  getLogs(params={}) {
    const qs = new URLSearchParams(params);
    return this._get('/admin/crawler/logs?' + qs.toString());
  },

  // 主页：分区概览统计
  getHome(range='all') {
    const qs = new URLSearchParams();
    if (range) qs.set('range', range);
    return this._get('/admin/crawler/home.json?' + qs.toString());
  },
};


// ---- CD2 URL helpers (scheme + host) ----
function cd2SplitUrl(full) {
  const s = String(full || '').trim();
  if (s.startsWith('https://')) return { scheme: 'https://', host: s.slice('https://'.length) };
  if (s.startsWith('http://'))  return { scheme: 'http://',  host: s.slice('http://'.length) };
  // legacy / invalid: treat as host only (UI will show it), but do NOT auto-infer for requests
  return { scheme: 'http://', host: s };
}
function cd2JoinUrl(scheme, host) {
  const sch = (scheme === 'https://' ? 'https://' : 'http://');
  let h = String(host || '').trim();
  // remove any accidental scheme pasted into host
  h = h.replace(/^https?:\/\//, '');
  if (!h) throw new Error('请先填写 CD2 地址（主机:端口）');
  return sch + h;
}

function registerCrawlerActionHandlers() {
  if (typeof window.registerActionHandlers !== 'function') return;
  window.registerActionHandlers({
    'crawler-open-section-home': ({ dataset }) => CrawlerUI.openSectionFromHome(dataset.sectionName || ''),
    'crawler-corner-deliver': ({ event, element, dataset }) => CrawlerUI.cornerDeliver(event, dataset.itemId || '', dataset.deliverTo || '', element),
    'crawler-corner-copy-magnet': ({ event, element, dataset }) => CrawlerUI.cornerCopyMagnet(event, dataset.itemId || '', dataset.magnet || '', element),
    'crawler-apply-quick-search': ({ dataset }) => CrawlerUI.applyQuickSearch(dataset.text || ''),
    'crawler-deliver-with-btn': ({ element, dataset }) => CrawlerUI.deliverWithBtn(element, dataset.itemId || '', dataset.deliverTo || ''),
    'crawler-copy-text': ({ dataset }) => CrawlerUI.copyText(dataset.text || '', dataset.message || '已复制'),
    'crawler-run-sub-now': ({ dataset }) => CrawlerUI.runSubNow(dataset.subId || ''),
    'crawler-open-sub-modal': ({ dataset }) => CrawlerUI.openSubModal(dataset.subId || ''),
    'crawler-open-plan-modal': ({ dataset }) => CrawlerUI.openPlanModal(dataset.planId || ''),
    'crawler-toggle-sub': ({ dataset }) => CrawlerUI.toggleSub(dataset.subId || '', dataset.enabled === 'true'),
    'crawler-delete-sub': ({ dataset }) => CrawlerUI.deleteSub(dataset.subId || ''),
    'crawler-scroll-to-plans': () => CrawlerUI.scrollToPlans(),
    'crawler-run-plan-once': ({ dataset }) => CrawlerUI.runPlanOnce(dataset.planId || ''),
    'crawler-apply-plan': ({ dataset }) => CrawlerUI.applyPlan(dataset.planId || ''),
    'crawler-view-runs-for-plan': ({ dataset }) => CrawlerUI.viewRunsForPlan(dataset.planId || ''),
    'crawler-delete-plan': ({ dataset }) => CrawlerUI.deletePlan(dataset.planId || ''),
    'crawler-retry-task': ({ dataset }) => CrawlerUI.retryTask(dataset.taskId || ''),
    'crawler-copy-element-text': ({ dataset }) => CrawlerUI.copyElementText(dataset.elementId || '', dataset.message || '已复制'),
    'crawler-open-run': ({ dataset }) => CrawlerUI.openRun(dataset.runId || ''),
  });
}

function initCrawlerActions() {
  document.addEventListener('click', (e) => {
    const overlayEl = e.target.closest('[data-overlay-close]');
    if (overlayEl && e.target === overlayEl) {
      const overlay = overlayEl.dataset.overlayClose;
      if (overlay === 'drawer') { CrawlerUI.closeDrawer(e); return; }
      CrawlerUI._maybeCloseOverlay(e, overlay);
      return;
    }
    const actionEl = e.target.closest('[data-action]');
    if (!actionEl) return;
    const action = actionEl.dataset.action;
    switch (action) {
      case 'switch-tab': e.preventDefault(); CrawlerUI.switchTab(actionEl.dataset.tab); break;
      case 'set-quick-filter': e.preventDefault(); CrawlerUI.setQuickFilter(actionEl.dataset.filter); break;
      case 'refresh-items': e.preventDefault(); CrawlerUI.refreshItems(); break;
      case 'clear-item-filters': e.preventDefault(); CrawlerUI.clearItemFilters(); break;
      case 'open-plan-modal': e.preventDefault(); CrawlerUI.openPlanModal(); break;
      case 'refresh-runs': e.preventDefault(); CrawlerUI.refreshRuns(); break;
      case 'subs-scan-now': e.preventDefault(); CrawlerUI.subsScanNow(); break;
      case 'open-sub-modal': e.preventDefault(); CrawlerUI.openSubModal(); break;
      case 'refresh-tasks': e.preventDefault(); CrawlerUI.refreshTasks(); break;
      case 'retry-failed-tasks': e.preventDefault(); CrawlerUI.retryFailedTasks(); break;
      case 'tasks-prev': e.preventDefault(); CrawlerUI.tasksPrev(); break;
      case 'tasks-next': e.preventDefault(); CrawlerUI.tasksNext(); break;
      case 'toggle-pass': e.preventDefault(); CrawlerUI.togglePass(actionEl.dataset.target); break;
      case 'save-config-section': e.preventDefault(); CrawlerUI.saveConfigSection(actionEl.dataset.section); break;
      case 'reset-config-section': e.preventDefault(); CrawlerUI.resetConfigSection(actionEl.dataset.section); break;
      case 'test-cd2': e.preventDefault(); CrawlerUI.testCD2(); break;
      case 'test-115': e.preventDefault(); CrawlerUI.test115(); break;
      case 'close-drawer': e.preventDefault(); CrawlerUI.closeDrawer(); break;
      case 'close-sub-modal': e.preventDefault(); CrawlerUI.closeSubModal(); break;
      case 'open-picker': e.preventDefault(); CrawlerUI.openPicker(actionEl.dataset.picker); break;
      case 'save-subscription': e.preventDefault(); CrawlerUI.saveSubscription(); break;
      case 'close-plan-modal': e.preventDefault(); CrawlerUI.closePlanModal(); break;
      case 'validate-plan-cron': e.preventDefault(); CrawlerUI.validatePlanCron(); break;
      case 'save-plan': e.preventDefault(); CrawlerUI.savePlan(); break;
      case 'close-picker': e.preventDefault(); CrawlerUI.closePicker(); break;
      case 'apply-picker': e.preventDefault(); CrawlerUI.applyPicker(); break;
    }
  });
}

const CrawlerUI = {
  state: {
    tab: 'home',
    configTab: 'base',
    debounceTimers: {},
    config: null,         // merged config
    meta: null,           // subscription modal meta
    // No implicit default save paths. Leave empty until user configures.
    defaults: { save115: '', saveCD2: '' },
    activity: [],
    homeSectionsLast: [],
    // Items caching + cursor paging (内容墙 next_cursor)
    itemsCache: [],
    itemsCursor: '',
    itemsHasMore: true,
    itemsLoading: false,
    itemsPageSize: 60,
    itemsReqSeq: 0,
    quickFilter: '', // unread/undelivered/failed/subhit
    range: 'all',

    // Plans (Step2 PR1)
    plans: [],
    activePlanId: null,
    runs: [],
    runsPlanId: null,
    selectedRunId: null,

    // Deliveries (PR3)
    tasksOffset: 0,
    tasksLimit: 50,
    lastSubScans: [],
  },

  init() {
    initCrawlerActions();
    // Restore range (all/24h/7d) and keep Home+Items in sync
    try {
      const saved = localStorage.getItem('crawler_range') || '';
      if (saved) this.state.range = saved;
    } catch (e) {}
    const timeSel = document.getElementById('itemFilterTime');
    if (timeSel && this.state.range) timeSel.value = this.state.range;
    this.updateHomeRangeBadge(this.state.range);

    // Items filters
    if (timeSel) timeSel.addEventListener('change', () => this.onRangeChange());
    const srcSel = document.getElementById('itemFilterSource');
    if (srcSel) srcSel.addEventListener('change', () => this.debouncedRefreshItems());
    const secSel = document.getElementById('itemFilterSection');
    if (secSel) secSel.addEventListener('change', () => this.debouncedRefreshItems());
    const stSel = document.getElementById('itemFilterStatus');
    if (stSel) stSel.addEventListener('change', () => this.debouncedRefreshItems());
    const sortSel = document.getElementById('itemFilterSort');
    if (sortSel) sortSel.addEventListener('change', () => this.debouncedRefreshItems());
    const qInput = document.getElementById('itemSearch');
    if (qInput) qInput.addEventListener('input', () => this.debouncedRefreshItems());

    let initialTab = 'home';
    try {
      const params = new URLSearchParams(window.location.search || '');
      const qTab = String(params.get('tab') || params.get('page') || '').trim().toLowerCase();
      if (['home', 'overview', 'runs', 'subs', 'deliveries', 'config'].includes(qTab)) {
        initialTab = qTab;
      }
    } catch (e) {}
    this.state.tab = initialTab;
    this.loadMeta().finally(() => this.refreshAll());
    this.switchTab(initialTab, { silent: true });

    // ---- bind simple events (safe when elements missing) ----
    // Subscriptions (new UI: table + modal)
    const subSearch = document.getElementById('subSearch');
    if (subSearch) subSearch.addEventListener('input', () => this.debounce('subSearch', () => this.refreshSubs(), 250));
    const subEnabledSel = document.getElementById('subFilterEnabled');
    if (subEnabledSel) subEnabledSel.addEventListener('change', () => this.refreshSubs());

    // Poster grid: use event delegation (more reliable than inline onclick on iOS/webview)
    this.bindPosterGridEvents();

    // 内容墙：滚动分页加载（next_cursor）
    this.setupItemsInfiniteScroll();
  },

  bindPosterGridEvents() {
    const grid = document.getElementById('itemsGrid');
    if (!grid) return;
    if (grid.__boundPosterEvents) return;
    grid.__boundPosterEvents = true;

    grid.addEventListener('click', (evt) => {
      const t = evt.target;
      if (!(t instanceof Element)) return;

      // UX: 卡片本身就是“详情入口”。
      // 之前的角标按钮在 iOS/webview 上容易误触/拦截点击，且用户已明确不需要。
      const card = t.closest('.crawler-poster-card');
      if (card) {
        evt.preventDefault();
        const itemId = card.getAttribute('data-itemid') || '';
        if (itemId) this.openItemDrawer(itemId);
      }
    }, { passive: false });
  },

  async loadMeta() {
    try {
      const r = await CrawlerAPI.getMeta();
      const n = this.normalizeApiResp(r);
      this.state.meta = n.ok ? (n.data || null) : null;
    } catch (e) {
      console.warn('loadMeta failed', e);
      this.state.meta = null;
    }
  },

  pushActivity(msg) {
    const t = new Date();
    const hh = String(t.getHours()).padStart(2,'0');
    const mm = String(t.getMinutes()).padStart(2,'0');
    this.state.activity.unshift(`${hh}:${mm} ${msg}`);
    this.state.activity = this.state.activity.slice(0, 6);
    const box = document.getElementById('activityBox');
    if (box) {
      box.innerHTML = this.state.activity.map(x => `<div>${this.escapeHtml(x)}</div>`).join('');
    }
  },

  toast(msg, type='info') {
    if (typeof showToast === 'function') showToast(msg, type);
  },

  getErrMsg(resp, fallback='error') {
    // Extract a human-readable error message from mixed API shapes
    const r = (resp && typeof resp === 'object') ? resp : null;
    if (!r) return fallback;
    // crawler unified: {ok:false, error:{code,message,details}}
    if (r.error) {
      if (typeof r.error === 'string') return (r.message || r.error || fallback);
      if (typeof r.error === 'object') return (r.error.message || r.error.code || r.message || fallback);
    }
    // other shapes: {ok:false, detail:'...'} or {success:false, msg:'...'}
    return (r.detail || r.message || r.msg || fallback);
  },

  normalizeApiResp(resp) {
    // Backward/forward compatibility: normalize mixed API shapes into {ok,data,meta,error}.

    // 1) Standard envelope: {success,data,error,trace_id,timestamp,meta?}
    if (resp && typeof resp === 'object' && Object.prototype.hasOwnProperty.call(resp, 'success') && typeof resp.success === 'boolean') {
      return { ok: !!resp.success, data: resp.data, meta: resp.meta || null, error: resp.error || null };
    }

    // 2) Legacy wrapper (after PR1 ok-stripping): {data:..., meta:..., error:...} (no ok)
    if (resp && typeof resp === 'object' && !Object.prototype.hasOwnProperty.call(resp, 'ok') && Object.prototype.hasOwnProperty.call(resp, 'data')) {
      const keys = Object.keys(resp);
      const onlyWrapperKeys = keys.every(k => (k === 'data' || k === 'meta' || k === 'error'));
      if (onlyWrapperKeys && (Object.prototype.hasOwnProperty.call(resp, 'meta') || Object.prototype.hasOwnProperty.call(resp, 'error'))) {
        return { ok: true, data: resp.data, meta: resp.meta || null, error: resp.error || null };
      }
    }

    // 3) Legacy wrapper: {ok,data,meta?,error?}
    if (resp && typeof resp === 'object' && Object.prototype.hasOwnProperty.call(resp, 'ok') && Object.prototype.hasOwnProperty.call(resp, 'data')) {
      return { ok: !!resp.ok, data: resp.data, meta: resp.meta || null, error: resp.error || null };
    }

    // 4) Already-unwrapped business payload
    return { ok: true, data: resp, meta: null, error: null };
  },

  respData(resp) {
    return this.normalizeApiResp(resp).data;
  },

  /* ===== UI formatting helpers ===== */
  fmtTs(ts, { withYear = false, withSec = false } = {}) {
    // Accept ISO string / unix ms / Date. Return local time string, no microseconds, no timezone noise.
    if (!ts) return '-';
    let d = null;
    try {
      if (ts instanceof Date) d = ts;
      else d = new Date(ts);
    } catch (e) { d = null; }
    if (!d || isNaN(d.getTime())) return String(ts);

    const now = new Date();
    const sameYear = d.getFullYear() === now.getFullYear();

    const Y = d.getFullYear();
    const M = String(d.getMonth() + 1).padStart(2, '0');
    const D = String(d.getDate()).padStart(2, '0');
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    const ss = String(d.getSeconds()).padStart(2, '0');

    const datePart = (withYear || !sameYear) ? `${Y}-${M}-${D}` : `${M}-${D}`;
    return withSec ? `${datePart} ${hh}:${mm}:${ss}` : `${datePart} ${hh}:${mm}`;
  },

  humanStatus(st) {
    const s = String(st || '').toLowerCase();
    if (!s) return '-';
    if (s === 'success' || s === 'ok') return '成功';
    if (s === 'failed' || s === 'fail' || s.includes('fail')) return '失败';
    if (s === 'running') return '运行中';
    if (s === 'pending' || s === 'queued') return '排队中';
    if (s === 'submitted') return '已受理';
    return st;
  },

  summarizeError(errFull, maxLen = 120) {
    const raw = String(errFull || '').trim();
    if (!raw) return '-';
    // Prefer first line; strip excessive whitespace; shorten long hex ids in preview (details still keeps full text)
    let s = raw.split('\n')[0] || raw;
    s = s.replace(/\s+/g, ' ').trim();

    // Shorten typical ids: task_id=..., scan_id=..., long hex blobs
    s = s.replace(/(task_id|scan_id|item_id)=([0-9a-fA-F]{8})[0-9a-fA-F]{8,}/g, '$1=$2…');
    s = s.replace(/\b([0-9a-fA-F]{8})[0-9a-fA-F]{16,}\b/g, '$1…');

    // Pull err=CODE if present and prepend for quick glance
    const m = raw.match(/\berr=([A-Za-z0-9_\-\.]+)\b/);
    if (m && m[1] && !s.includes(m[1])) {
      s = `${m[1]} · ${s}`;
    }

    if (s.length > maxLen) s = s.slice(0, maxLen - 1) + '…';
    return s || '-';
  },

  respMeta(resp) {
    return this.normalizeApiResp(resp).meta || {};
  },

  debounce(key, fn, wait=300) {
    clearTimeout(this.state.debounceTimers[key]);
    this.state.debounceTimers[key] = setTimeout(fn, wait);
  },

  debouncedRefreshItems() { this.debounce('items', () => this.refreshItems(), 250); },
  debouncedRefreshSubs() { this.debounce('subs', () => this.refreshSubs(), 250); },

  getCurrentRange() {
    const v = document.getElementById('itemFilterTime')?.value || this.state.range || 'all';
    return (v === '24h' || v === '7d' || v === 'all') ? v : 'all';
  },

  updateHomeRangeBadge(range) {
    const el = document.getElementById('homeRangeBadge');
    if (!el) return;
    const map = { all: '全部', '24h': '24h', '7d': '7天' };
    el.textContent = `时间范围：${map[range] || '全部'}`;
  },

  onRangeChange() {
    const r = this.getCurrentRange();
    this.state.range = r;
    try { localStorage.setItem('crawler_range', r); } catch (e) {}
    this.updateHomeRangeBadge(r);
    // Keep Home (section counts) and Items (poster feed) aligned
    this.refreshHome();
    this.debouncedRefreshItems();
  },

  syncCrawlerTabQuery(tab) {
    try {
      const url = new URL(window.location.href);
      url.searchParams.set('page', 'crawler');
      url.searchParams.set('tab', tab);
      history.replaceState(null, '', `${url.pathname}?${url.searchParams.toString()}`);
    } catch (e) {}
  },

  switchTab(tab, opts={}) {
    this.state.tab = tab;

    document.querySelectorAll('.hotlist-tab').forEach(btn => {
      btn.classList.toggle('active', btn.getAttribute('data-tab') === tab);
    });
    document.querySelectorAll('.crawler-mobile-actions [data-tab]').forEach(btn => {
      btn.classList.toggle('hotlist-btn-primary', btn.getAttribute('data-tab') === tab);
      btn.classList.toggle('hotlist-btn-secondary', btn.getAttribute('data-tab') !== tab);
    });

    const panels = ['home','overview','runs','subs','deliveries','config'];
    panels.forEach(p => {
      const el = document.getElementById('tab-' + p);
      if (el) el.style.display = (p === tab) ? '' : 'none';
    });

    if (opts.syncUrl !== false) {
      this.syncCrawlerTabQuery(tab);
    }

    if (!opts.silent) {
      if (tab === 'home') { this.refreshHome(); this.refreshItems(); }
      if (tab === 'overview') { this.refreshPlans(); }
      if (tab === 'runs') { this.refreshRuns(); }
      if (tab === 'subs') this.refreshSubs();
      if (tab === 'deliveries') this.refreshTasks(true);
      if (tab === 'config') this.refreshConfig();
    }
  },

  async refreshAll() {
    await Promise.allSettled([this.refreshStatus(), this.refreshConfig()]);
    // Refresh current tab only
    this.switchTab(this.state.tab, { silent: false });
  },

  async refreshStatus() {
    try {
      const st = await CrawlerAPI.getStatus();
      const n = this.normalizeApiResp(st);
      this.updateStatusPanel(n.data, null);
    } catch (e) {
      // 重要：即使取不到状态，也要给 UI 一个可读的“未连接/未启动”提示
      this.updateStatusPanel(null, e);
      this.toast('状态获取失败', 'error');
    }
  },

  badgeText(type, ok) {
    if (type === 'unknown') return '—';
    if (type === 'missing') return '○ 未配置';
    if (type === 'testing') return '● 检测中…';
    if (type === 'ok') return '● 正常';
    if (type === 'fail') return '● 失败';
    return ok ? '● 正常' : '● 失败';
  },

  
  updateStatusPanel(st, err) {
    const set = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
    // 旧版模板有 stHint；新版没有，但这里保留兼容（存在则显示）
    const hint = document.getElementById('stHint');

    if (!st) {
      set('stCrawler', '● 未连接');
      set('stDb', '● 未连接');
      set('stCron', '● 未连接');
      set('stSubs', '● 未连接');
      set('stQueue', '● 未连接');
      set('stDeliver', '● 未连接');
      set('stCircuit', '● 未连接');
      set('stDbPath', '');
      this.setVal('cfg_db_path', '');
      const cHint = document.getElementById('stCircuitHint');
      if (cHint) cHint.style.display = 'none';
      if (hint) {
        hint.style.display = '';
        hint.textContent = '无法获取状态：请检查服务是否启动、反代是否正确。';
      }
      return;
    }

    const d = st;
    const cOk = !!(d?.crawler?.ok ?? d?.crawler?.enabled);
    const dbOk = !!d?.db?.ok;
    const cronEnabled = !!d?.cron?.enabled;

    set('stCrawler', cOk ? '● 正常' : '● 不可用');
    set('stDb', dbOk ? '● 已连接' : '● 未连接');
    set('stCron', cronEnabled ? ('● 已启用  ' + (d?.cron?.expr || '')) : ('○ 未启用  ' + (d?.cron?.expr || '')));

    const p115 = d?.deliver?.to115 ? '115:●' : '115:○';
    let pcd2 = 'CD2:○';
    if (d?.deliver?.toCD2) {
      pcd2 = d?.deliver?.cd2_ok ? 'CD2:●' : 'CD2:×';
    }
    const pnot = (d?.deliver?.notify_enabled === false) ? '通知:○' : '通知:●';
    set('stDeliver', `${p115}  ${pcd2}  ${pnot}`);

    const s = d?.subs || {};
    if (!s?.ok) {
      set('stSubs', '○ 未就绪');
    } else {
      const enabled = Math.max(0, parseInt(String(s.enabled ?? 0), 10) || 0);
      const total = Math.max(0, parseInt(String(s.total ?? 0), 10) || 0);
      const running = Math.max(0, parseInt(String(s.running_scans ?? 0), 10) || 0);
      const lastStatus = this.humanStatus(s.last_status || '');
      const lastAt = s.last_scan_at ? this.fmtTs(s.last_scan_at, { withYear: true }) : '-';
      if (running > 0) {
        set('stSubs', `● 扫描中(${running})  启用:${enabled}/${total}`);
      } else {
        const lastInfo = (lastStatus && lastStatus !== '-') ? `最近:${lastStatus}${lastAt !== '-' ? '@' + lastAt : ''}` : '最近:无';
        set('stSubs', `○ 空闲  启用:${enabled}/${total}  ${lastInfo}`);
      }
    }

    const q = d?.queue || {};
    if (!q?.ok) {
      set('stQueue', '○ 未就绪');
    } else {
      const jq = q?.jobs || {};
      const dq = q?.delivery || {};
      const jPending = Math.max(0, parseInt(String(jq.pending ?? 0), 10) || 0);
      const jRunning = Math.max(0, parseInt(String(jq.running ?? 0), 10) || 0);
      const jFailed = Math.max(0, parseInt(String(jq.failed ?? 0), 10) || 0);
      const dPending = Math.max(0, parseInt(String(dq.pending ?? 0), 10) || 0);
      const dSubmitted = Math.max(0, parseInt(String(dq.submitted ?? 0), 10) || 0);
      const dRunning = Math.max(0, parseInt(String(dq.running ?? 0), 10) || 0);
      const dFailed = Math.max(0, parseInt(String(dq.failed ?? 0), 10) || 0);
      set('stQueue', `采集 p:${jPending}/r:${jRunning}/f:${jFailed}  投递 p:${dPending}/s:${dSubmitted}/r:${dRunning}/f:${dFailed}`);
    }

    const cCfg = d?.circuit?.config || {};
    const cStats = d?.circuit?.stats || {};
    const cFailThreshold = Math.max(1, parseInt(String(cCfg.fail_threshold ?? 4), 10) || 4);
    const cTracked = Math.max(0, parseInt(String(cStats.tracked_hosts ?? 0), 10) || 0);
    const cOpen = Math.max(0, parseInt(String(cStats.open_hosts ?? 0), 10) || 0);
    const cMaxFails = Math.max(0, parseInt(String(cStats.max_failures ?? 0), 10) || 0);
    const cMaxWait = Math.max(0, parseFloat(String(cStats.max_cool_down_left_s ?? 0)) || 0);
    set('stCircuit', `阈值:${cFailThreshold}  打开:${cOpen}/${cTracked}  最大失败:${cMaxFails}  最长冷却:${cMaxWait.toFixed(1)}s`);
    const cHint = document.getElementById('stCircuitHint');
    if (cHint) {
      const hosts = Array.isArray(d?.circuit?.hosts) ? d.circuit.hosts : [];
      const top = hosts
        .slice(0, 3)
        .map(h => {
          const host = String(h?.host || h?.key || '').trim() || '-';
          const fails = parseInt(String(h?.fails ?? 0), 10) || 0;
          const left = parseFloat(String(h?.cool_down_left_s ?? 0)) || 0;
          const flag = h?.is_open ? 'open' : 'closed';
          return `${host}(${flag},f=${fails},left=${left.toFixed(1)}s)`;
        });
      const sm = d?.web_access?.metrics || {};
      const st = sm?.totals || {};
      const sRows = Array.isArray(sm?.rows) ? sm.rows : [];
      const webAccessParts = [];
      const browserType = String(d?.web_access?.browser_type || '').trim();
      if (browserType) webAccessParts.push(`browser:${browserType}`);
      if (Number.isFinite(st?.success_rate)) webAccessParts.push(`访问成功率:${(Number(st.success_rate) * 100).toFixed(1)}%`);
      if (Number.isFinite(st?.challenge_rate)) webAccessParts.push(`挑战率:${(Number(st.challenge_rate) * 100).toFixed(1)}%`);
      if (Number.isFinite(st?.latency_p95_ms)) webAccessParts.push(`P95:${Number(st.latency_p95_ms).toFixed(0)}ms`);
      if (Number.isFinite(st?.session_refresh_count)) webAccessParts.push(`会话刷新:${Number(st.session_refresh_count).toFixed(0)}`);
      if (Number.isFinite(st?.fallback_depth)) webAccessParts.push(`回退深度:${Number(st.fallback_depth).toFixed(2)}`);
      const webAccessTop = sRows.slice(0, 2).map(r => {
        const src = String(r?.source || '-');
        const host = String(r?.host || '-');
        const sr = Number.isFinite(r?.success_rate) ? (Number(r.success_rate) * 100).toFixed(0) : '0';
        const cr = Number.isFinite(r?.challenge_rate) ? (Number(r.challenge_rate) * 100).toFixed(0) : '0';
        return `${src}@${host}(s=${sr}%,c=${cr}%)`;
      });
      const texts = [];
      if (top.length) texts.push('熔断 Top: ' + top.join(' | '));
      if (webAccessParts.length) texts.push('Web Access: ' + webAccessParts.join('  ') + (webAccessTop.length ? (' · ' + webAccessTop.join(' | ')) : ''));
      if (texts.length) {
        cHint.style.display = '';
        cHint.textContent = texts.join('；');
      } else {
        cHint.style.display = 'none';
      }
    }

    const dbPath = d?.db?.path_masked || d?.db?.path || '';
    set('stDbPath', dbPath ? ('DB Path: ' + dbPath) : '');
    this.setVal('cfg_db_path', dbPath);

    if (!cOk || !dbOk) {
      if (hint) {
        hint.style.display = '';
        hint.textContent = (d?.crawler?.reason || '不可用').slice(0, 260);
      }
    } else if (hint) {
      hint.style.display = 'none';
    }
  },

  /* ===== Items (Poster Feed) ===== */
  async refreshItems() {
    // Reset cursor paging state
    this.state.itemsCursor = '';
    this.state.itemsHasMore = true;
    this.state.itemsCache = [];
    this.state.itemsReqSeq = (this.state.itemsReqSeq || 0) + 1;

    // UI feedback
    const countEl = document.getElementById('itemsCount');
    if (countEl) countEl.textContent = '加载中…';
    this.updateItemsLoadIndicator();

    // First page
    await this.loadMoreItems({ reset: true, reqSeq: this.state.itemsReqSeq });
  },

  setupItemsInfiniteScroll() {
    const grid = document.getElementById('itemsGrid');
    if (!grid) return;

    // create indicator + sentinel once
    const parent = grid.parentElement;
    if (!parent) return;

    let indicator = document.getElementById('itemsLoadMore');
    if (!indicator) {
      indicator = document.createElement('div');
      indicator.id = 'itemsLoadMore';
      indicator.className = 'crawler-muted';
      indicator.style.cssText = 'padding: 0 12px 12px; display:none;';
      indicator.textContent = '滚动加载中…';
      parent.appendChild(indicator);
    }

    let sentinel = document.getElementById('itemsSentinel');
    if (!sentinel) {
      sentinel = document.createElement('div');
      sentinel.id = 'itemsSentinel';
      sentinel.style.cssText = 'height: 1px; width: 100%;';
      parent.appendChild(sentinel);
    }

    // IntersectionObserver (preferred)
    try {
      if (this._itemsObserver) {
        try { this._itemsObserver.disconnect(); } catch (_e) {}
      }
      if ('IntersectionObserver' in window) {
        this._itemsObserver = new IntersectionObserver((entries) => {
          const e0 = entries && entries[0];
          if (!e0 || !e0.isIntersecting) return;
          this.loadMoreItems({ reset: false, reqSeq: this.state.itemsReqSeq });
        }, { root: null, rootMargin: '800px 0px', threshold: 0.01 });
        this._itemsObserver.observe(sentinel);
      } else {
        // Fallback: scroll listener (best-effort)
        if (!this._itemsScrollBound) {
          this._itemsScrollBound = true;
          window.addEventListener('scroll', () => {
            try {
              const rect = sentinel.getBoundingClientRect();
              if (rect.top < (window.innerHeight + 800)) {
                this.loadMoreItems({ reset: false, reqSeq: this.state.itemsReqSeq });
              }
            } catch (_e) {}
          }, { passive: true });
        }
      }
    } catch (e) {
      console.warn('setupItemsInfiniteScroll failed', e);
    }
  },

  updateItemsLoadIndicator() {
    const ind = document.getElementById('itemsLoadMore');
    if (!ind) return;
    if (this.state.itemsLoading) {
      ind.style.display = '';
      ind.textContent = '滚动加载中…';
      return;
    }
    if (this.state.itemsHasMore) {
      ind.style.display = '';
      ind.textContent = '继续下滑加载更多…';
      return;
    }
    // no more
    if (this.state.itemsCache && this.state.itemsCache.length) {
      ind.style.display = '';
      ind.textContent = '已加载完毕';
    } else {
      ind.style.display = 'none';
    }
  },

  _getItemsQueryParams(cursor = '') {
    const source = document.getElementById('itemFilterSource')?.value || '';
    const section = document.getElementById('itemFilterSection')?.value || '';
    const status = document.getElementById('itemFilterStatus')?.value || '';
    const time = document.getElementById('itemFilterTime')?.value || '24h';
    const sort = document.getElementById('itemFilterSort')?.value || 'newest';
    const q = document.getElementById('itemSearch')?.value || '';

    const params = { limit: this.state.itemsPageSize || 60, range: time, sort: sort };
    if (cursor) params.cursor = cursor;
    if (q) params.q = q;
    if (source) params.source = source;
    if (section) params.section = section;
    if (status) params.status = status;
    return { params, source, section, status, time, sort, q };
  },

  _appendItemsToCache(rawItems) {
    const arr = Array.isArray(rawItems) ? rawItems : [];
    if (!arr.length) return;
    const cache = Array.isArray(this.state.itemsCache) ? this.state.itemsCache : [];
    const seen = new Set(cache.map(it => String(it.item_id || it.id || '')));
    arr.forEach(it => {
      const id = String(it.item_id || it.id || '');
      if (!id || seen.has(id)) return;
      seen.add(id);
      cache.push(it);
    });
    this.state.itemsCache = cache;
  },

  async loadMoreItems({ reset = false, reqSeq = 0 } = {}) {
    if (this.state.itemsLoading) return;
    if (!this.state.itemsHasMore && !reset) return;

    const cursor = reset ? '' : (this.state.itemsCursor || '');
    const { params, source, section, status, time, sort } = this._getItemsQueryParams(cursor);

    this.state.itemsLoading = true;
    this.updateItemsLoadIndicator();

    try {
      const resp = await CrawlerAPI.listItems(params);
      // If user changed filters quickly, discard stale response
      if (reqSeq && reqSeq !== this.state.itemsReqSeq) return;

      const n = this.normalizeApiResp(resp);
      if (!n || n.ok === false) throw new Error(this.getErrMsg(n, 'items_failed'));

      const data = n.data;
      const rawItems = Array.isArray(data) ? data : (data && Array.isArray(data.items) ? data.items : []);
      if (reset) this.state.itemsCache = [];
      this._appendItemsToCache(rawItems);

      const meta = n.meta || {};
      this.fillItemSourceOptions(meta?.sources || []);
      this.fillItemSectionOptions(meta?.sections || []);

      const nextCursor = (meta && (meta.next_cursor || meta.nextCursor)) || '';
      this.state.itemsCursor = String(nextCursor || '');
      this.state.itemsHasMore = !!this.state.itemsCursor && (Array.isArray(rawItems) && rawItems.length >= (this.state.itemsPageSize || 60));

      // Re-render with client-side quick filters
      const items = this.applyItemFilters(this.state.itemsCache, { source, section, status, time, sort, quick: this.state.quickFilter });
      this.renderPosterGrid(items);
      const countEl = document.getElementById('itemsCount');
      if (countEl) countEl.textContent = `显示 ${items.length} / 已加载 ${this.state.itemsCache.length}`;
      document.getElementById('itemsEmpty').style.display = items.length ? 'none' : '';
    } catch (e) {
      console.warn('loadMoreItems failed', e);
      this.toast('加载最新内容失败', 'error');
      // stop auto-load on hard failures to avoid endless retries
      this.state.itemsHasMore = false;
    } finally {
      this.state.itemsLoading = false;
      this.updateItemsLoadIndicator();
    }
  },

  setQuickFilter(kind) {
    this.state.quickFilter = (this.state.quickFilter === kind) ? '' : String(kind || '');
    // UI highlight
    const ids = ['quickUnread','quickUndelivered','quickFailed','quickSubHit'];
    ids.forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      const map = { quickUnread:'unread', quickUndelivered:'undelivered', quickFailed:'failed', quickSubHit:'subhit' };
      const active = this.state.quickFilter && (map[id] === this.state.quickFilter);
      el.classList.toggle('hotlist-btn-primary', !!active);
      el.classList.toggle('hotlist-btn-secondary', !active);
    });
    this.refreshItems();
  },

  applyItemFilters(items, { source='', section='', status='', time='24h', sort='newest', quick='' } = {}) {
    const norm = (s) => String(s || '').trim();
    const getStatus = (it) => {
      const st = (it.status || '').toLowerCase();
      if (st === 'failed' || st.includes('fail') || it.failed) return 'failed';
      if (st === 'delivered' || st.includes('deliver') || it.delivered) return 'delivered';
      return 'undelivered';
    };
    const parseTime = (it) => {
      const t = it.publish_time || it.publish_date || it.created_at || it.updated_at;
      if (!t) return null;
      const d = new Date(t);
      return isNaN(d.getTime()) ? null : d;
    };

    const now = Date.now();
    let msWindow = null;
    if (time === '24h') msWindow = 24 * 3600 * 1000;
    if (time === '7d') msWindow = 7 * 24 * 3600 * 1000;

    let out = (items || []).slice();

    if (source) {
      const s0 = norm(source);
      out = out.filter(it => norm(it.source) === s0);
    }
    if (section) {
      const sec0 = norm(section);
      out = out.filter(it => norm(it.section || it.category) === sec0);
    }
    if (status) {
      const st0 = norm(status);
      out = out.filter(it => getStatus(it) === st0);
    }

    // quick filters
    if (quick === 'undelivered' || quick === 'unread') {
      out = out.filter(it => getStatus(it) === 'undelivered');
    } else if (quick === 'failed') {
      out = out.filter(it => getStatus(it) === 'failed');
    } else if (quick === 'subhit') {
      out = out.filter(it => !!it.sub_hit);
    }

    if (msWindow != null) {
      out = out.filter(it => {
        const d = parseTime(it);
        if (!d) return true; // keep unknown
        return (now - d.getTime()) <= msWindow;
      });
    }

    // sort
    const key = (it) => {
      const d = parseTime(it);
      return d ? d.getTime() : 0;
    };
    out.sort((a,b) => (sort === 'oldest') ? (key(a)-key(b)) : (key(b)-key(a)));
    return out;
  },

  fillItemSectionOptions(sections) {
    const sel = document.getElementById('itemFilterSection');
    if (!sel) return;
    const cur = sel.value || '';
    const opts = ['<option value="">板块：全部</option>']
      .concat((sections || []).filter(Boolean).map(s => `<option value="${this.escapeAttr(s)}">${this.escapeHtml(s)}</option>`));
    sel.innerHTML = opts.join('');
    // restore current if still exists
    if (cur) sel.value = cur;
  },

  /* ===== Home (Overview Cards) ===== */
  async refreshHome() {
    const hintEl = document.getElementById('homeHint');
    const range = this.getCurrentRange();
    this.updateHomeRangeBadge(range);
    // 默认列表：即使后端挂了也要展示（count=0）
    const defaults = (CRAWLER_DEFAULT_SECTIONS || []).map(name => ({ name, count: 0 }));

    // 先渲染默认列表，避免白屏
    this.state.homeSectionsLast = defaults;
    this.renderHomeSectionList(defaults);
    if (hintEl) { hintEl.style.display = ''; hintEl.textContent = '加载中…（如无入库数据会显示为 0）'; }

    try {
      const resp = await CrawlerAPI.getHome(range);
      const n = this.normalizeApiResp(resp);
      if (!n.ok) throw new Error(this.getErrMsg(resp, 'home_failed'));
      const data = n.data || {};
      const sections = data.sections || [];

      // 用真实统计覆盖默认卡片；同时把“未在默认列表里”的分区追加在后面
      const map = new Map(sections.map(x => [String(x.name || ''), Number(x.count || 0)]));
      const merged = defaults.map(x => ({ name: x.name, count: map.get(x.name) ?? 0 }));
      const extras = sections.filter(x => !CRAWLER_DEFAULT_SECTIONS.includes(String(x.name || '')));
      const finalList = merged.concat(extras);

      this.state.homeSectionsLast = finalList;
      this.renderHomeSectionList(finalList);

      if (hintEl) hintEl.style.display = 'none';
    } catch (e) {
      // 失败也要保持默认卡片 + 给出可读原因
      if (hintEl) {
        hintEl.style.display = '';
        hintEl.textContent = '无法加载统计：NSFW 采集服务未启动/数据库未连接（请先修复依赖 bs4 或检查 CRAWLER_DB_PATH）。';
      }
      this.toast('加载主页概览失败', 'error');
    }
  },

  renderHomeSectionList(sections) {
    const box = document.getElementById('homeSections');
    if (!box) return;
    const cur = document.getElementById('itemFilterSection')?.value || '';
    const html = (sections || []).filter(x => (x && x.name)).map(it => {
      const name = String(it.name || '');
      const count = Number(it.count || 0);
      const active = (cur && name === cur) ? ' active' : '';
      return `
        <button class="crawler-section-row${active}" data-action="crawler-open-section-home" data-section-name="${this.escapeAttr(name)}">
          <span class="crawler-section-name">${this.escapeHtml(name)}</span>
          <span class="crawler-section-count">${this.formatNumber(count)}</span>
        </button>
      `;
    }).join('') || '<div class="crawler-muted">暂无板块</div>';
    box.innerHTML = html;
  },

  openSectionFromHome(sectionName) {
    // 在主页内容墙直接按板块筛选
    const sel = document.getElementById('itemFilterSection');
    if (sel) sel.value = sectionName || '';
    this.refreshItems();
    this.renderHomeSectionList(this.state.homeSectionsLast || []);
  },

  formatNumber(n) {
    try { return Number(n || 0).toLocaleString('en-US'); } catch (e) { return String(n || 0); }
  },

  fillItemSourceOptions(sources) {
    const sel = document.getElementById('itemFilterSource');
    if (!sel) return;
    const current = sel.value || '';
    const keep = new Set(Array.from(sel.options).map(o => o.value));
    sources.forEach(s => {
      if (!keep.has(s)) {
        const opt = document.createElement('option');
        opt.value = s;
        opt.textContent = s;
        sel.appendChild(opt);
      }
    });
    // keep selection
    sel.value = current;
  },

  statusToBadge(item) {
    // backend uses: undelivered / delivered / failed (and sometimes delivering)
    const st = (item.status || '').toLowerCase();

    // terminal failed
    if (st === 'failed' || st.includes('fail')) return { cls:'fail', text:'失败' };

    // in-progress (submitted/pending/running/delivering)
    if (
      st === 'delivering' ||
      st === 'submitted' ||
      st === 'pending' ||
      st === 'running' ||
      st.includes('delivering')
    ) {
      return { cls:'work', text:'投递中' };
    }

    // terminal success
    if (st === 'delivered') return { cls:'done', text:'已完成' };
    if (st === 'undelivered') return { cls:'new', text:'新' };

    // fallback: by flags / last task
    if (item.failed) return { cls:'fail', text:'失败' };
    if (item.delivered) return { cls:'done', text:'已完成' };
    const last = String(item.last_task_status || '').toLowerCase();
    if (['pending','running','submitted'].includes(last)) return { cls:'work', text:'投递中' };
    return { cls:'new', text:'新' };
  },

  renderPosterGrid(items) {
    const grid = document.getElementById('itemsGrid');
    if (!grid) return;
    const defaults = this.state.defaults;

    // IMPORTANT: config is stored in state.config (not state.cfg).
    // When only one deliver target is enabled, auto-pick it for the single "投递" button.
    const cfg = this.state.config || {};
    const enabled115 = !!(cfg.deliver_115 && cfg.deliver_115.enabled);
    const enabledCD2 = !!(cfg.deliver_cd2 && cfg.deliver_cd2.enabled);
    const autoDeliverTo = (enabledCD2 && !enabled115) ? 'cd2' : (enabled115 ? '115' : (enabledCD2 ? 'cd2' : ''));

    grid.innerHTML = items.map(it => {
      const title = this.escapeHtml(it.title || it.name || '未命名');
      const badge = this.statusToBadge(it);
      const idRaw = (it.item_id || it.id || '').toString();
      const id = this.escapeAttr(idRaw);
      const magnet = (it.magnet || it.magnet_uri || '').toString().trim();
      // 方案B：后端数据来自 public.article，不一定有本地封面文件。
      // 优先使用 cover_url / poster_url（通常由 preview_images 第一张推导），
      // 再回退到本地 cover 接口（若未来实现了本地缓存封面）。
      const coverUrl = (it.cover_url || it.poster_url || it.poster || '').trim() || (idRaw ? `/admin/crawler/cover/${idRaw}?w=360&h=540` : '');
      const cover = coverUrl
        ? `<img src="${this.escapeAttr(coverUrl)}" alt="">`
        : `<div class="crawler-poster-fallback"><svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14M3 10h4M17 10h4M3 14h4M17 14h4"/></svg></div>`;
      const dt0 = String((defaults && defaults.deliver_to) ? defaults.deliver_to : autoDeliverTo);
      const deliverTo = (dt0 === '115' && !enabled115 && enabledCD2) ? 'cd2' : dt0;
      const deliverBtns = (() => {
        if (enabled115 && enabledCD2) {
          return `
            <button class="crawler-corner-btn" title="投递到 115" data-action="crawler-corner-deliver" data-item-id="${id}" data-deliver-to="115">投递 115</button>
            <button class="crawler-corner-btn" title="投递到 CD2" data-action="crawler-corner-deliver" data-item-id="${id}" data-deliver-to="cd2">投递 CD2</button>
          `;
        }
        if (deliverTo) {
          const lbl = (deliverTo === '115') ? '投递 115' : '投递 CD2';
          return `<button class="crawler-corner-btn" title="投递" data-action="crawler-corner-deliver" data-item-id="${id}" data-deliver-to="${this.escapeAttr(deliverTo)}">${lbl}</button>`;
        }
        return `<button class="crawler-corner-btn" title="投递" disabled>投递</button>`;
      })();
      return `
      <div class="crawler-poster-card" data-itemid="${id}">
        <div class="crawler-poster-cover">
          ${cover}
          <div class="crawler-status-badge ${badge.cls}">${badge.text}</div>

          
          <div class="crawler-corner-actions">
            ${deliverBtns}
            <button class="crawler-corner-btn" title="复制磁力链接（用于离线/投递）" ${(!idRaw && !magnet)?'disabled':''} data-action="crawler-corner-copy-magnet" data-item-id="${id}" data-magnet="${this.escapeAttr(magnet)}">复制磁力链接</button>
          </div>

        </div>
        <div class="crawler-poster-meta">
          <div class="crawler-poster-title" title="${title}">${title}</div>
          <div class="crawler-poster-subline">${this.escapeHtml(String(it.source||''))}${(it.section||it.category)?' · ':''}${this.escapeHtml(String(it.section||it.category||''))}</div>
        </div>
      </div>`;
    }).join('');
  },

  
  sanitizeMagnet(raw) {
    // 去首尾空格 + 去掉换行/空白字符 + 去零宽字符，确保复制内容“干净”
    return String(raw || '')
      .replace(/[\u200B-\u200D\uFEFF]/g, '')
      .replace(/\s+/g, '')
      .trim();
  },

// Corner actions (prevent triggering card click)
  async cornerDeliver(evt, itemId, deliverTo, btnEl=null) {
    try { if (evt) evt.stopPropagation(); } catch(e) {}
    // 立即给“点上了”的按钮反馈（和复制磁力链接一致：0.8s 后恢复）
    this.flashBtn(btnEl, '已提交', 800);
    try { await this.deliverWithBtn(btnEl, itemId, deliverTo); } catch(_e) {}
  },

  async cornerCopyMagnet(evt, itemId, magnet, btnEl) {
    try { if (evt) evt.stopPropagation(); } catch(e) {}
    let m = this.sanitizeMagnet(magnet);

    if (!m && itemId) {
      // Fallback: fetch full item to get magnet
      try {
        const resp = await CrawlerAPI.getItem(itemId);
        if (!resp || resp.ok === false) throw new Error(this.getErrMsg(resp, 'item_failed'));
        const it = resp.data || {};
        m = this.sanitizeMagnet((it.magnet || it.magnet_uri || ''));
      } catch (e) {
        this.toast('获取磁力失败：' + (e?.message || 'unknown'), 'error');
        return;
      }
    }

    if (!m) {
      this.toast('无磁力链接', 'warn');
      try { if (btnEl) btnEl.disabled = true; } catch(e) {}
      return;
    }

    this.copyText(m, '已复制磁力链接', btnEl);
  },

  async openItemDrawer(itemId) {
    try {
      const resp = await CrawlerAPI.getItem(itemId);
      if (!resp || resp.ok === false) throw new Error(this.getErrMsg(resp, 'item_failed'));
      const it = resp.data || null;
      const tasks = Array.isArray(it.delivery_tasks) ? it.delivery_tasks : (Array.isArray(it.tasks) ? it.tasks : []);
      if (!it) { this.toast('未找到条目', 'warn'); return; }

      const title = it.title || it.name || '';
      document.getElementById('drawerTitle').textContent = title || '详情';

      const badge = this.statusToBadge(it);
      const magnet = (it.magnet || it.magnet_uri || '').trim();
      const detailUrl = (it.detail_url || '').trim();
      const publishTime = it.publish_time || it.publish_date || '';
      const code = (it.code || '').trim();
      const sizeMb = (it.size_mb ?? '').toString();
      const reso = (it.resolution || '').trim();
      const dur = (it.duration_sec ?? '').toString();
      const studio = (it.studio || '').trim();
      const website = (it.website || '').trim();
      const author = (it.author || '').trim();
      const section = (it.section || '').trim();
      const category = (it.category || '').trim();
      const offline = (it.offline_status || '').trim();
      const offlineMethod = (it.offline_method || '').trim();
      const offlineJob = (it.offline_job_id || '').trim();
      const coverUrl = (it.cover_url || it.poster_url || it.cover || '').trim();

      // actors / tags / preview urls
      const actors = Array.isArray(it.actors) ? it.actors : [];
      const tags = Array.isArray(it.tags) ? it.tags : [];
      const previews = Array.isArray(it.preview_urls) ? it.preview_urls : [];

      const kvRow = (k, v, isHtml=false, kIsHtml=false) => {
        const kk = kIsHtml ? (k || '-') : this.escapeHtml(k);
        const vv = isHtml ? v : this.escapeHtml(v || '-');
        return `<div>${kk}</div><div>${vv}</div>`;
      };

      const linkHtml = detailUrl
        ? `<a href="${this.escapeAttr(detailUrl)}" target="_blank" rel="noreferrer">打开原帖</a>`
        : '-';

      const actorsHtml = actors.length
        ? actors.map(a => `<span class="crawler-chip" data-action="crawler-apply-quick-search" data-text="${this.escapeAttr(a)}">${this.escapeHtml(a)}</span>`).join(' ')
        : '-';
      const tagsHtml = tags.length
        ? tags.map(t => `<span class="crawler-chip">${this.escapeHtml(t)}</span>`).join(' ')
        : '-';

      const previewsHtml = previews.length
        ? `<div class="crawler-preview-row">${previews.slice(0,8).map(u => `<a href="${this.escapeAttr(u)}" target="_blank" rel="noreferrer"><img src="${this.escapeAttr(u)}" alt=""/></a>`).join('')}</div>`
        : '';

      const tasksHtml = tasks.length
        ? `
          <div class="crawler-subtitle">最近投递</div>
          <table class="crawler-mini-table">
            <thead><tr><th>时间</th><th>目标</th><th>状态</th><th>错误</th></tr></thead>
            <tbody>
              ${tasks.slice(0,10).map(t => {
                const ts = this.escapeHtml(t.updated_at || t.created_at || '');
                const to = this.escapeHtml(t.deliver_to || '');
                const st = this.escapeHtml(t.status || '');
                const er = this.escapeHtml(t.error || '');
                return `<tr><td>${ts}</td><td>${to}</td><td>${st}</td><td title="${er}">${er}</td></tr>`;
              }).join('')}
            </tbody>
          </table>
        `
        : '';

      const html = `
        <div class="crawler-badge ${badge.cls}">${badge.text}</div>
        ${coverUrl ? `<div class="crawler-detail-cover"><img src="${this.escapeAttr(coverUrl)}" alt=""/></div>` : ''}
        <div class="crawler-kv">
          ${kvRow('TID <span class="crawler-help" title="条目在系统内的唯一编号（用于搜索/投递/定位）">?</span>', itemId, false, true)}
          ${kvRow('标题', title)}
          ${kvRow('来源', it.source || '-')}
          ${kvRow('板块', section)}
          ${kvRow('分类', category)}
          ${kvRow('发布时间', publishTime)}
          ${kvRow('原帖', linkHtml, true)}
          ${kvRow('番号', code)}
          ${kvRow('演员', actorsHtml, true)}
          ${kvRow('标签', tagsHtml, true)}
          ${kvRow('大小(MB)', sizeMb)}
          ${kvRow('清晰度', reso)}
          ${kvRow('时长(s)', dur)}
          ${kvRow('制作', studio)}
          ${kvRow('站点', website)}
          ${kvRow('作者', author)}
          ${kvRow('离线状态', offline)}
          ${kvRow('离线方式', offlineMethod)}
          ${kvRow('离线任务', offlineJob)}
          ${kvRow('入库时间', it.created_at || '-')}
          ${kvRow('更新时间', it.updated_at || '-')}
          ${kvRow('磁力链接 <span class="crawler-help" title="用于离线/投递的下载链接；可复制到播放器/下载器，或直接点投递按钮。">?</span>', magnet ? `<div style="word-break:break-all;">${this.escapeHtml(magnet)}</div>` : '-', true, true)}
        </div>
        ${previewsHtml}
        ${tasksHtml}
        <div style="display:flex; gap:10px; margin-top:12px;">
          ${this.state?.config?.deliver_115?.enabled ? `<button class="hotlist-btn hotlist-btn-primary" data-action="crawler-deliver-with-btn" data-item-id="${this.escapeAttr(itemId)}" data-deliver-to="115">投递 115</button>` : ``}
          ${this.state?.config?.deliver_cd2?.enabled ? `<button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-deliver-with-btn" data-item-id="${this.escapeAttr(itemId)}" data-deliver-to="cd2">投递 CD2</button>` : ``}
          <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-copy-text" data-text="${this.escapeAttr(magnet)}" data-message="已复制磁力链接">复制磁力链接</button>
        </div>
      `;
      document.getElementById('drawerBody').innerHTML = html;
      document.getElementById('itemDrawer').style.display = '';
    } catch (e) {
      this.toast('加载详情失败：' + (e?.message || 'unknown'), 'error');
    }
  },

  applyQuickSearch(text) {
    const inp = document.getElementById('itemSearch');
    if (inp) {
      inp.value = text || '';
      this.debouncedRefreshItems();
    }
  },

  clearItemFilters() {
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
    set('itemFilterSource', '');
    set('itemFilterSection', '');
    set('itemFilterStatus', '');
    set('itemFilterTime', '24h');
    set('itemFilterSort', 'newest');
    set('itemSearch', '');
    this.state.quickFilter = '';
    // reset quick buttons style
    ['quickUnread','quickUndelivered','quickFailed','quickSubHit'].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      el.classList.remove('hotlist-btn-primary');
      el.classList.add('hotlist-btn-secondary');
    });
    this.onRangeChange();
    this.renderHomeSectionList(this.state.homeSectionsLast || []);
  },

  closeDrawer(evt) {
    if (evt && evt.target && evt.target.id !== 'itemDrawer') return;
    const el = document.getElementById('itemDrawer');
    if (el) el.style.display = 'none';
  },

  async quickDeliver(itemId, deliverTo) {
    const save_path = (deliverTo === '115')
      ? (this.state.defaults.save115 || '')
      : (this.state.defaults.saveCD2 || '');

    // UI 成败只判断：投递接口是否成功返回（HTTP 2xx）
    try {
      await CrawlerAPI.deliver(itemId, deliverTo, save_path);
    } catch (e) {
      this.toast('投递失败：' + (e?.message || 'unknown'), 'error');
      this.pushActivity(`投递：${deliverTo} 失败`);
      throw e;
    }

    // 投递接口成功返回（= 已入队/已受理）。下载完成与 TG 通知由后台轮询/回调完成。
    try { this.toast(`已加入队列：${deliverTo}（下载完成后通知）`, 'success'); } catch (_e) {}
    try { this.pushActivity(`投递：${deliverTo} 已入队`); } catch (_e) {}

    // Refresh tasks + items to reflect status (best-effort)
    try { await this.refreshTasks(); } catch (e) { console.warn('refreshTasks failed', e); }
    try { await this.refreshItems(); } catch (e) { console.warn('refreshItems failed', e); }
  },

  // Deliver with button feedback (like "复制磁力链接" flash state)
  async deliverWithBtn(btnEl, itemId, deliverTo) {
    const prev = btnEl ? btnEl.innerHTML : null;
    const prevDisabled = btnEl ? btnEl.disabled : null;
    try {
      if (btnEl) { btnEl.disabled = true; btnEl.innerHTML = '提交中...'; }
    } catch(e) {}

    try {
      await this.quickDeliver(itemId, deliverTo);
      // 成功：短暂显示“已受理/已投递”再恢复
      this.flashBtn(btnEl, '已受理', 800, prev, prevDisabled);
    } catch (e) {
      this.flashBtn(btnEl, '失败', 800, prev, prevDisabled);
      throw e;
    } finally {
      // quickDeliver 内部已 toast；这里不额外 toast。
    }
  },

  
  /* ===== Subscriptions (Table) ===== */
  async refreshSubs() {
    const q = (document.getElementById('subSearch')?.value || '').trim().toLowerCase();
    const enabledFilter = (document.getElementById('subFilterEnabled')?.value || 'all').trim();

    try {
      const resp = await CrawlerAPI.listSubscriptions({});
      const n = this.normalizeApiResp(resp);
      if (!n || n.ok === false) throw new Error(this.getErrMsg(n, 'subs_failed'));

      const subs = Array.isArray(n.data) ? n.data : [];
      this.state.subs = subs;

      let filtered = subs;

      // UI 下拉框值：all / 1(启用) / 0(停用)
      // 兼容旧值：enabled / disabled
      const ef = String(enabledFilter || 'all').trim().toLowerCase();
      if (ef === '1' || ef === 'enabled' || ef === 'true') {
        filtered = filtered.filter(s => !!(s.is_enabled ?? s.enabled));
      } else if (ef === '0' || ef === 'disabled' || ef === 'false') {
        filtered = filtered.filter(s => !(s.is_enabled ?? s.enabled));
      }

      if (q) {
        filtered = filtered.filter(s => {
          const rule = s.rule || {};
          const sources = (rule.sources || []).join(' ');
          const secs = JSON.stringify(rule.sections_by_source || {});
          const kws = (rule.keywords || []).join(' ');
          const targets = (Array.isArray(s.deliver_targets) ? s.deliver_targets : []).join(',');
          const paths = (s.save_paths && typeof s.save_paths === 'object') ? JSON.stringify(s.save_paths) : '';
          const blob = `${s.id||''} ${s.name||''} ${sources} ${secs} ${kws} ${targets} ${s.deliver_to||''} ${s.save_path||''} ${paths}`.toLowerCase();
          return blob.includes(q);
        });
      }

      this.renderSubsList(filtered);

      const countEl = document.getElementById('subsCount');
      if (countEl) countEl.textContent = `共 ${filtered.length} 条`;
      const empty = document.getElementById('subsEmpty');
      if (empty) empty.style.display = filtered.length ? 'none' : '';


      // PR3: subscription scanner status + history (best-effort)
      try { await this.refreshSubScanner(); } catch (e) { console.warn('refreshSubScanner failed', e); }
    } catch (e) {
      console.error(e);
      this.toast('加载订阅失败', 'error');
    }
  },

  // 新版订阅页是“表格 + 弹窗编辑”，这里渲染表格 tbody
  renderSubsList(subs) {
    const tbody = document.getElementById('subsTbody');
    const cards = document.getElementById('subsCards');
    if (!tbody && !cards) return;
    if (tbody) tbody.innerHTML = '';

    const arr = Array.isArray(subs) ? subs : [];

    const toText = (arr, max=4) => {
      const a = Array.isArray(arr) ? arr.filter(Boolean) : [];
      if (!a.length) return '-';
      if (a.length <= max) return a.join(' / ');
      return a.slice(0, max).join(' / ') + ` …(+${a.length-max})`;
    };

    const cardParts = [];

    arr.forEach(s => {
      const rule = s.rule || {};
      const sources = Array.isArray(rule.sources) ? rule.sources : (rule.source ? [rule.source] : []);
      const secBy = (rule.sections_by_source && typeof rule.sections_by_source === 'object') ? rule.sections_by_source : {};
      const sectionsFlat = [];
      Object.keys(secBy || {}).forEach(src => {
        const secs = Array.isArray(secBy[src]) ? secBy[src] : [];
        secs.forEach(x => sectionsFlat.push(`${src}:${x}`));
      });

      const keywords = Array.isArray(rule.keywords) ? rule.keywords : [];

      const targets = Array.isArray(s.deliver_targets) && s.deliver_targets.length
        ? s.deliver_targets
        : (s.deliver_to ? [s.deliver_to] : []);
      const paths = (s.save_paths && typeof s.save_paths === 'object') ? s.save_paths : {};
      const p115 = paths['115'] || (s.deliver_to === '115' ? (s.save_path || '') : '') || '';
      const pcd2 = paths['cd2'] || (s.deliver_to === 'cd2' ? (s.save_path || '') : '') || '';

      const enabled = !!(s.is_enabled ?? s.enabled);
      const notify = (s.notify_enabled !== false);
      const sid = String(s.id || '');

      // ------- desktop table row -------
      if (tbody) {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td class="col-src">${this.escapeHtml(toText(sources, 3))}</td>
          <td class="col-sec">${this.escapeHtml(toText(sectionsFlat, 3))}</td>
          <td class="col-key">${this.escapeHtml(toText(keywords, 5))}</td>
          <td class="col-del">${this.escapeHtml(targets.map(t => (t === '115' ? '115' : 'CD2')).join(' + ') || '-')}</td>
          <td class="col-path">
            <div style="display:flex;flex-direction:column;gap:2px;">
              ${targets.includes('115') ? `<div><span class="crawler-badge">115</span> ${this.escapeHtml(p115 || '默认')}</div>` : ''}
              ${targets.includes('cd2') ? `<div><span class="crawler-badge">CD2</span> ${this.escapeHtml(pcd2 || '默认')}</div>` : ''}
              ${(!targets.includes('115') && !targets.includes('cd2')) ? '<div>-</div>' : ''}
            </div>
          </td>
          <td class="col-st">
            <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
              ${enabled ? '<span class="crawler-badge ok">启用</span>' : '<span class="crawler-badge">停用</span>'}
              ${notify ? '<span class="crawler-badge ok">通知</span>' : '<span class="crawler-badge">不通知</span>'}
            </div>
          </td>
          <td class="col-act">
            <div style="display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap; align-items:flex-start;">
              <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-run-sub-now" data-sub-id="${this.escapeAttr(sid)}">运行一次</button>
              <details class="crawler-more">
                <summary title="更多操作">⋯</summary>
                <div class="crawler-more-menu">
                  <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-open-sub-modal" data-sub-id="${this.escapeAttr(sid)}">编辑</button>
                  <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-toggle-sub" data-sub-id="${this.escapeAttr(sid)}" data-enabled="${enabled ? 'false' : 'true'}">${enabled ? '停用' : '启用'}</button>
                  <button class="hotlist-btn hotlist-btn-danger" data-action="crawler-delete-sub" data-sub-id="${this.escapeAttr(sid)}">删除</button>
                </div>
              </details>
            </div>
          </td>
        `;
        tbody.appendChild(tr);
      }

      // ------- mobile card -------
      if (cards) {
        const title = this.escapeHtml(s.name || (sid ? ('订阅 ' + sid) : '订阅'));
        const badges = [
          enabled ? '<span class="crawler-badge ok">启用</span>' : '<span class="crawler-badge">停用</span>',
          notify ? '<span class="crawler-badge ok">通知</span>' : '<span class="crawler-badge">不通知</span>',
        ].join(' ');

        const menu = `
          <details class="crawler-more">
            <summary title="更多操作">⋯</summary>
            <div class="crawler-more-menu">
              <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-open-sub-modal" data-sub-id="${this.escapeAttr(sid)}">编辑</button>
              <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-toggle-sub" data-sub-id="${this.escapeAttr(sid)}" data-enabled="${enabled ? 'false' : 'true'}">${enabled ? '停用' : '启用'}</button>
              <button class="hotlist-btn hotlist-btn-danger" data-action="crawler-delete-sub" data-sub-id="${this.escapeAttr(sid)}">删除</button>
            </div>
          </details>
        `;

        cardParts.push(`
          <div class="crawler-card-item">
            <div class="crawler-card-head">
              <div style="min-width:0;">
                <div class="crawler-card-title">${title}</div>
                <div class="crawler-card-sub">${badges}</div>
              </div>
              <div style="display:flex; gap:8px; align-items:flex-start;">
                <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-run-sub-now" data-sub-id="${this.escapeAttr(sid)}">运行一次</button>
                ${menu}
              </div>
            </div>
            <div class="crawler-card-kv">
              <div class="k">来源</div><div class="v">${this.escapeHtml(toText(sources, 6))}</div>
              <div class="k">板块</div><div class="v">${this.escapeHtml(toText(sectionsFlat, 6))}</div>
              <div class="k">关键词</div><div class="v">${this.escapeHtml(toText(keywords, 8))}</div>
              <div class="k">投递</div><div class="v">${this.escapeHtml(targets.map(t => (t === '115' ? '115' : 'CD2')).join(' + ') || '-')}</div>
              <div class="k">路径</div>
              <div class="v">
                ${targets.includes('115') ? `<div><span class="crawler-badge">115</span> ${this.escapeHtml(p115 || '默认')}</div>` : ''}
                ${targets.includes('cd2') ? `<div style="margin-top:4px;"><span class="crawler-badge">CD2</span> ${this.escapeHtml(pcd2 || '默认')}</div>` : ''}
                ${(!targets.includes('115') && !targets.includes('cd2')) ? '-' : ''}
              </div>
            </div>
          </div>
        `);
      }
    });

    if (cards) {
      cards.innerHTML = cardParts.join('') || '<div class="crawler-empty">暂无订阅规则。点击「新建订阅」开始。</div>';
    }
  },


  // PR3: subscription scanner status/history
  async refreshSubScanner() {
    const card = document.getElementById('subsScanCard');
    if (!card) return;

    const setText = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = (txt === undefined || txt === null) ? '-' : String(txt); };

    // 1) status
    try {
      const resp = await CrawlerAPI.subscriptionScanStatus();
      const n = this.normalizeApiResp(resp);
      const data = n?.data || {};
      const cron = data?.cron_expr || '-';
      setText('subsCronExpr', cron);

      const last = data?.last_scan || null;
      if (!last) {
        setText('subsLastScanAt', '-');
        setText('subsLastHit', 0);
        setText('subsLastTasks', 0);
        setText('subsLastHint', '暂无扫描历史（首次运行/DB 未初始化时属正常）。');
      } else {
        const t = last.finished_at || last.started_at || '-';
        const tFmt = this.fmtTs(t, { withYear: true });
        const stHuman = this.humanStatus(last.status || '');
        const sum = last.summary || {};
        const hit = sum.items_found ?? sum.hit_items ?? 0;
        const tasks = sum.tasks_created ?? sum.created_tasks ?? 0;
        const errs = sum.errors ?? 0;
        setText('subsLastScanAt', `${tFmt}（${stHuman}）`);
        setText('subsLastHit', hit);
        setText('subsLastTasks', tasks);
        setText('subsLastHint', `scan_id=${last.id || ''} · trigger=${last.trigger || ''} · errors=${errs}`);
      }
    } catch (e) {
      console.warn('subscriptionScanStatus failed', e);
      setText('subsLastHint', '获取扫描状态失败：请查看服务日志。');
    }

    // 2) history
    try {
      const resp = await CrawlerAPI.listSubscriptionScans({ limit: 10, offset: 0 });
      const n = this.normalizeApiResp(resp);
      const scans = Array.isArray(n?.data) ? n.data : [];
      this.state.lastSubScans = scans;
      this.renderSubScanHistory(scans);
    } catch (e) {
      console.warn('listSubscriptionScans failed', e);
      this.renderSubScanHistory([]);
    }
  },

  renderSubScanHistory(scans) {
    const tb = document.getElementById('subsScanHistoryTbody');
    const cards = document.getElementById('subsScanHistoryCards');
    const empty = document.getElementById('subsScanHistoryEmpty');
    if (!tb && !cards) return;

    const arr = Array.isArray(scans) ? scans : [];
    if (empty) empty.style.display = arr.length ? 'none' : '';

    if (tb) {
      tb.innerHTML = arr.map(s => {
        const sum = s.summary || {};
        const t = this.escapeHtml(this.fmtTs(s.finished_at || s.started_at || '-', { withYear: true }));
        const trig = this.escapeHtml(s.trigger || '-');
        const st = this.escapeHtml(s.status || '-');
        const hit = this.escapeHtml(String(sum.items_found ?? sum.hit_items ?? 0));
        const tasks = this.escapeHtml(String(sum.tasks_created ?? sum.created_tasks ?? 0));
        const errs = this.escapeHtml(String(sum.errors ?? 0));
        const sidRaw = String(s.id || '');
        const sid = this.escapeHtml(sidRaw);
        const sidShort = sid ? sid.slice(0, 8) + '…' : '-';
        return `
          <tr>
            <td>${t}</td>
            <td>${trig}</td>
            <td>${st}</td>
            <td>${hit}</td>
            <td>${tasks}</td>
            <td>${errs}</td>
            <td title="${this.escapeAttr(sidRaw)}">${sidRaw ? `<code style="cursor:pointer;" data-action="crawler-copy-text" data-text="${this.escapeAttr(sidRaw)}">${sidShort}</code>` : '-'}</td>
          </tr>
        `;
      }).join('');
    }

    if (cards) {
      cards.innerHTML = arr.map(s => {
        const sum = s.summary || {};
        const t = this.escapeHtml(this.fmtTs(s.finished_at || s.started_at || '-', { withYear: true }));
        const trig = this.escapeHtml(s.trigger || '-');
        const st = this.escapeHtml(s.status || '-');
        const hit = this.escapeHtml(String(sum.items_found ?? sum.hit_items ?? 0));
        const tasks = this.escapeHtml(String(sum.tasks_created ?? sum.created_tasks ?? 0));
        const errs = this.escapeHtml(String(sum.errors ?? 0));
        const sidRaw = String(s.id || '');
        const sid = this.escapeHtml(sidRaw);
        const sidShort = sid ? sid.slice(0, 8) + '…' : '-';
        return `
          <div class="crawler-card-item">
            <div class="crawler-card-head">
              <div style="min-width:0;">
                <div class="crawler-card-title">${t}</div>
                <div class="crawler-card-sub">触发：${trig} · 状态：${st}</div>
              </div>
              <div>${sidRaw ? `<code style="cursor:pointer;" data-action="crawler-copy-text" data-text="${this.escapeAttr(sidRaw)}">${sidShort}</code>` : '-'}</div>
            </div>
            <div class="crawler-card-kv">
              <div class="k">命中</div><div class="v">${hit}</div>
              <div class="k">新增任务</div><div class="v">${tasks}</div>
              <div class="k">错误数</div><div class="v">${errs}</div>
            </div>
          </div>
        `;
      }).join('') || '<div class="crawler-empty">暂无扫描历史。</div>';
    }
  },

  async subsScanNow() {
    const btn = document.getElementById('btnSubsScanNow');
    const prev = btn ? btn.innerHTML : null;
    const prevDis = btn ? btn.disabled : null;
    try { if (btn) { btn.disabled = true; btn.innerHTML = '扫描中...'; } } catch(e) {}

    try {
      const resp = await CrawlerAPI.subscriptionScanNow();
      const n = this.normalizeApiResp(resp);
      const r = n?.data || {};
      const sum = r.summary || {};
      const tasks = sum.tasks_created ?? 0;
      const hit = sum.items_found ?? 0;
      this.toast(`扫描完成：命中 ${hit}，新增任务 ${tasks}`, (r.status === 'failed') ? 'error' : 'success');
      this.pushActivity('订阅：手动扫描');
    } catch (e) {
      console.error(e);
      this.toast('扫描失败：请查看日志', 'error');
    } finally {
      this.flashBtn(btn, '已触发', 600, prev, prevDis);
      try { await this.refreshSubScanner(); } catch (e) {}
      try { await this.refreshTasks(true); } catch (e) {}
      try { await this.refreshItems(); } catch (e) {}
    }
  },

  async runSubNow(id) {
    const sid = String(id || '');
    if (!sid) return;
    try {
      const resp = await CrawlerAPI.subscriptionRunNow(sid);
      const n = this.normalizeApiResp(resp);
      const r = n?.data || {};
      const sum = r.summary || {};
      const tasks = sum.tasks_created ?? 0;
      const hit = sum.items_found ?? 0;
      this.toast(`已运行一次：命中 ${hit}，新增任务 ${tasks}`, (r.status === 'failed') ? 'error' : 'success');
      this.pushActivity('订阅：运行一次 ' + sid);
    } catch (e) {
      console.error(e);
      this.toast('运行失败：请查看日志', 'error');
    } finally {
      try { await this.refreshSubScanner(); } catch (e) {}
      try { await this.refreshTasks(true); } catch (e) {}
      try { await this.refreshItems(); } catch (e) {}
    }
  },

  // ⚠️ 说明：历史版本曾存在“左侧订阅列表 + 右侧表单编辑”的 UI。
  // 新版订阅页已切换为“表格 + 弹窗编辑”。为避免：
  // - 重复定义 renderSubsList 覆盖新版渲染逻辑
  // - 旧代码引用不存在的 DOM（subsList/subsSearch/editXXX）导致页面报错
  // 这里已移除旧版订阅 UI 相关代码。

  async toggleSub(id, enabled) {
    try {
      await CrawlerAPI.updateSubscription(id, { is_enabled: enabled });
      this.toast(enabled ? '已启用' : '已停用', 'success');
      this.pushActivity(`订阅：${enabled ? '启用' : '停用'} ${id}`);
      this.refreshSubs();
    } catch (e) {
      this.toast('操作失败', 'error');
    }
  },

  async deleteSub(id) {
    if (!confirm('确定删除该订阅？')) return;
    try {
      await CrawlerAPI.deleteSubscription(id);
      this.toast('已删除', 'success');
      this.pushActivity(`订阅：删除 ${id}`);
      this.refreshSubs();
    } catch (e) {
      this.toast('删除失败', 'error');
    }
  },

  _prepareSubModalOptions() {
    const meta = this.state.meta || {};

    // 1) sources
    const sources = meta.sources || [
      { id: 'sehuatang', label: '色花堂' },
      { id: 't66y', label: 'T66Y' },
    ];
    const srcEl = document.getElementById('subSource');
    if (srcEl) {
      srcEl.innerHTML = sources.map(s => `<option value="${this.escapeAttr(s.id)}">${this.escapeHtml(s.label || s.id)}（${this.escapeHtml(s.id)}）</option>`).join('');
    }

    // 2) sections candidates (datalist)
    this.onSubSourceChange();
  },
  onSubSourceChange() {
    const meta = this.state.meta || {};
    const sectionsBySource = meta.sections_by_source || {};

    const elSrc = document.getElementById('subSource');
    const elSec = document.getElementById('subSection');
    if (!elSrc || !elSec) return;

    let sources = Array.from(elSrc.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    if (!sources.length) {
      const defSource = (meta.defaults && meta.defaults.source) ? meta.defaults.source : 'sehuatang';
      sources = [defSource];
      // set default selection
      Array.from(elSrc.options || []).forEach(o => { o.selected = (o.value === defSource); });
    }

    // Build combined options: value = "source::section", label = "source / section"
    const prev = new Set(Array.from(elSec.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean));
    const options = [];
    sources.forEach(src => {
      const secs = (sectionsBySource[src] && sectionsBySource[src].length)
        ? sectionsBySource[src]
        : CRAWLER_DEFAULT_SECTIONS;
      secs.forEach(sec => {
        const val = `${src}::${sec}`;
        const label = `${src} / ${sec}`;
        options.push({ val, label, src });
      });
    });

    elSec.innerHTML = options.map(o => `<option value="${this.escapeAttr(o.val)}">${this.escapeHtml(o.label)}</option>`).join('');

    // restore selection if possible
    let restored = 0;
    Array.from(elSec.options || []).forEach(opt => {
      if (prev.has(opt.value)) {
        opt.selected = true;
        restored += 1;
      }
    });

    if (restored === 0) {
      // auto pick first section for each selected source
      const firstBySrc = {};
      options.forEach(o => {
        if (!(o.src in firstBySrc)) firstBySrc[o.src] = o.val;
      });
      Array.from(elSec.options || []).forEach(opt => {
        const src = (opt.value.split('::')[0] || '').trim();
        if (src && firstBySrc[src] === opt.value) opt.selected = true;
      });
    }
  },
openSubModal(id='') {
    const modal = document.getElementById('subModal');
    if (!modal) return;
    modal.classList.add('show');

    document.getElementById('subModalTitle').textContent = id ? '编辑订阅' : '添加订阅';
    document.getElementById('subId').value = id || '';

    // ensure modal selects populated
    this._prepareSubModalOptions();

    if (!id) {
      document.getElementById('subId').value = '';
      document.getElementById('subName').value = '';
      const defSource = (this.state.meta?.defaults?.source) || 'sehuatang';
      const srcSel = document.getElementById('subSource');
      Array.from(srcSel.options || []).forEach(op => { op.selected = (op.value === defSource); });
      this.onSubSourceChange();
      this._updatePickerTextFromSelect('subSource', 'subSourceText', 3);
      this._updatePickerTextFromSelect('subSection', 'subSectionText', 2);
      document.getElementById('subKeywords').value = '';
      // multi-deliver defaults: 115 enabled; CD2 disabled
      const def115 = this.state.defaults.save115 || '';
      const defCD2 = this.state.defaults.saveCD2 || '';
      const el115 = document.getElementById('subDeliver115');
      const elCD2 = document.getElementById('subDeliverCD2');
      if (el115) el115.checked = true;
      if (elCD2) elCD2.checked = false;
      this.setVal('subSavePath115', def115);
      this.setVal('subSavePathCD2', defCD2);
      document.getElementById('subNotifyEnabled').checked = true;
      document.getElementById('subEnabled').checked = true;
      return;
    }

    // Load from current table cache by refetch
    this.loadSubToModal(id);
  },

  async loadSubToModal(id) {
    try {
      const data = await CrawlerAPI.listSubscriptions({});
      const list = (data.data || data.subscriptions || []);
      const sub = list.find(s => (s.id || s.sub_id) === id);
      if (!sub) return;
      const rule = sub.rule || {};

      document.getElementById('subId').value = id;
      document.getElementById('subName').value = sub.name || '';

      const elSrc = document.getElementById('subSource');
      const elSec = document.getElementById('subSection');

      // sources (multi)
      const sources = (rule.sources && rule.sources.length) ? rule.sources : (rule.source ? [rule.source] : ['sehuatang']);
      Array.from(elSrc.options || []).forEach(op => { op.selected = sources.includes(op.value); });

      // refresh sections list based on the first selected source
      this.onSubSourceChange();

      const wanted = new Set();
      const secBy = rule.sections_by_source || {};
      sources.forEach(src => {
        const secs = (secBy && Array.isArray(secBy[src]) && secBy[src].length)
          ? secBy[src]
          : (rule.section ? [rule.section] : []);
        secs.forEach(sec => wanted.add(`${src}::${sec}`));
      });

      Array.from(elSec.options || []).forEach(op => { op.selected = wanted.has(op.value); });

      this._updatePickerTextFromSelect('subSource', 'subSourceText', 3);
      this._updatePickerTextFromSelect('subSection', 'subSectionText', 2);

      document.getElementById('subKeywords').value = (rule.keywords || []).join(',');
      // deliver targets
      const targets = Array.isArray(sub.deliver_targets) && sub.deliver_targets.length
        ? sub.deliver_targets
        : [(sub.deliver_to || '115')];
      const paths = (sub.save_paths && typeof sub.save_paths === 'object') ? sub.save_paths : {};
      this.setChecked('subDeliver115', targets.includes('115'));
      this.setChecked('subDeliverCD2', targets.includes('cd2'));
      this.setVal('subSavePath115', paths['115'] || (sub.deliver_to==='115' ? (sub.save_path||'') : '') || '');
      this.setVal('subSavePathCD2', paths['cd2'] || (sub.deliver_to==='cd2' ? (sub.save_path||'') : '') || '');
      document.getElementById('subNotifyEnabled').checked = (sub.notify_enabled !== false);
      document.getElementById('subEnabled').checked = !!(sub.is_enabled ?? sub.enabled);
    } catch (e) {
      this.toast('加载订阅失败', 'error');
    }
  },

  closeSubModal() {
    const modal = document.getElementById('subModal');
    if (modal) modal.classList.remove('show');
  },

  // ===================== 通用 Picker（替代 iOS 原生多选；参考热榜订阅弹窗） =====================
  _maybeCloseOverlay(ev, id) {
    if (!ev || !id) return;
    if (ev.target && ev.target.id === id) {
      if (id === 'subModal') this.closeSubModal();
      if (id === 'planModal') this.closePlanModal();
      if (id === 'pickerModal') this.closePicker();
    }
  },

  pickerState: { kind: '', options: [], selected: new Set(), multi: true },

  openPicker(kind) {
    this.pickerState = { kind, options: [], selected: new Set(), multi: true };

    const title = document.getElementById('pickerTitle');
    const list = document.getElementById('pickerList');
    const modal = document.getElementById('pickerModal');
    if (!title || !list || !modal) return;

    const meta = this.state.meta || {};

    // helpers
    const readSelected = (selectEl) => new Set(Array.from(selectEl?.selectedOptions || []).map(o => (o.value||'').trim()).filter(Boolean));

    if (kind === 'sub_source') {
      title.textContent = '选择来源（可多选）';
      const opts = (Array.isArray(meta.sources) ? meta.sources : []).map(s => {
        const id = (typeof s === 'string') ? s : (s.id || '');
        const label = (typeof s === 'string') ? s : (s.label || s.id || '');
        const txt = (label && label !== id) ? `${label} (${id})` : id;
        return { value: id, label: txt };
      }).filter(o => o.value);
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(document.getElementById('subSource'));
    } else if (kind === 'plan_source') {
      title.textContent = '选择计划来源（可多选）';
      const opts = (Array.isArray(meta.sources) ? meta.sources : []).map(s => {
        const id = (typeof s === 'string') ? s : (s.id || '');
        const label = (typeof s === 'string') ? s : (s.label || s.id || '');
        const txt = (label && label !== id) ? `${label} (${id})` : id;
        return { value: id, label: txt };
      }).filter(o => o.value);
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(document.getElementById('planSource'));
    } else if (kind === 'sub_section') {
      title.textContent = '选择板块（可多选）';
      const sel = document.getElementById('subSection');
      const opts = Array.from(sel?.options || []).map(o => ({ value: o.value, label: o.textContent || o.value }));
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(sel);
    } else if (kind === 'plan_section') {
      title.textContent = '选择计划板块（可多选）';
      const sel = document.getElementById('planSection');
      const opts = Array.from(sel?.options || []).map(o => ({ value: o.value, label: o.textContent || o.value }));
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(sel);
    } else {
      title.textContent = '请选择';
      this.pickerState.options = [];
      this.pickerState.selected = new Set();
    }

    // render
    const esc = (s) => this.escapeHtml(String(s ?? ''));
    list.innerHTML = this.pickerState.options.map((o, idx) => {
      const checked = this.pickerState.selected.has(o.value) ? 'checked' : '';
      return `
        <label class="crawler-picker-row">
          <input type="checkbox" data-idx="${idx}" ${checked} />
          <span>${esc(o.label)}</span>
        </label>
      `;
    }).join('');

    modal.classList.add('show');
  },

  closePicker() {
    document.getElementById('pickerModal')?.classList.remove('show');
  },

  applyPicker() {
    const kind = this.pickerState.kind;
    const list = document.getElementById('pickerList');
    if (!list) return;
    const checks = Array.from(list.querySelectorAll('input[type="checkbox"]'));
    const picked = new Set();
    checks.forEach((ck) => {
      const idx = Number(ck.getAttribute('data-idx'));
      if (!Number.isFinite(idx)) return;
      const opt = this.pickerState.options[idx];
      if (ck.checked && opt) picked.add(opt.value);
    });

    const applyToSelect = (selId) => {
      const sel = document.getElementById(selId);
      if (!sel) return;
      Array.from(sel.options || []).forEach(o => { o.selected = picked.has(o.value); });
    };

    if (kind === 'sub_source') {
      applyToSelect('subSource');
      this.onSubSourceChange();
      this._updatePickerTextFromSelect('subSource', 'subSourceText', 3);
      this._updatePickerTextFromSelect('subSection', 'subSectionText', 2);
    } else if (kind === 'plan_source') {
      applyToSelect('planSource');
      this.onPlanSourceChange();
      this._updatePickerTextFromSelect('planSource', 'planSourceText', 3);
      this._updatePickerTextFromSelect('planSection', 'planSectionText', 2);
    } else if (kind === 'sub_section') {
      applyToSelect('subSection');
      this._updatePickerTextFromSelect('subSection', 'subSectionText', 2);
    } else if (kind === 'plan_section') {
      applyToSelect('planSection');
      this._updatePickerTextFromSelect('planSection', 'planSectionText', 2);
    }

    this.closePicker();
  },

  _updatePickerTextFromSelect(selectId, textId, maxShow=3) {
    const sel = document.getElementById(selectId);
    const el = document.getElementById(textId);
    if (!sel || !el) return;
    const labels = Array.from(sel.selectedOptions || []).map(o => (o.textContent || o.value || '').trim()).filter(Boolean);
    if (!labels.length) { el.textContent = '请选择...'; return; }
    if (labels.length <= maxShow) { el.textContent = labels.join('、'); return; }
    el.textContent = `${labels.slice(0, maxShow).join('、')} 等${labels.length}项`;
  },

  // ===================== Plans (Step2 PR1) =====================
  async refreshPlans() {
    try {
      const resp = await CrawlerAPI.listPlans();
      const n = this.normalizeApiResp(resp);
      const data = n.data || {};
      const plans = Array.isArray(data.plans) ? data.plans : [];
      const active = data.active_plan_id || null;
      this.state.plans = plans;
      this.state.activePlanId = active;
      this.renderPlans();
      this.renderActivePlanSummary();
      // Also refresh config (active plan is bridged into overrides)
      this.refreshConfig();
    } catch (e) {
      console.error(e);
      this.toast('加载计划失败：请检查 SQLite 是否可用', 'error');
    }
  },

  renderActivePlanSummary() {
    const el = document.getElementById('activePlanSummary');
    if (!el) return;
    const activeId = this.state.activePlanId;
    const plans = this.state.plans || [];
    const p = activeId ? plans.find(x => String(x.id) === String(activeId)) : null;
    if (!p) {
      el.innerHTML = `
        <div style="line-height:1.7;">未设置当前执行计划。建议按步骤：<b>选择计划 → 设为当前 → 运行一次</b></div>
        <div style="margin-top:10px;">
          <button class="hotlist-btn hotlist-btn-primary" data-action="crawler-scroll-to-plans">去设置当前计划</button>
        </div>
      `;
      return;
    }
    const src = Array.isArray(p.sources) ? p.sources : [];
    const sec = (p.sections && typeof p.sections === 'object') ? p.sections : {};
    const parts = [];
    parts.push(`<b>${this.escapeHtml(p.name || '未命名')}</b>`);
    parts.push(`来源：${this.escapeHtml(src.join(', ') || '—')}`);
    if (src.includes('sehuatang')) {
      const ss = Array.isArray(sec.sehuatang) ? sec.sehuatang : [];
      parts.push(`色花堂板块：${this.escapeHtml(ss.length ? ss.join('、') : '默认板块')}`);
    }
    parts.push(`定时：${p.cron_enabled ? ('已启用 · ' + this.escapeHtml(p.cron_expr || '')) : '未启用'}`);
    el.innerHTML = parts.map(x => `<div>${x}</div>`).join('');
  },

  scrollToPlans() {
    const el = document.getElementById('plansList');
    if (el && typeof el.scrollIntoView === 'function') {
      try { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { el.scrollIntoView(); }
    }
  },

  renderPlans() {
    const box = document.getElementById('plansList');
    const empty = document.getElementById('plansEmpty');
    if (!box) return;
    const plans = this.state.plans || [];
    if (!plans.length) {
      if (empty) empty.style.display = '';
      box.innerHTML = '';
      return;
    }
    if (empty) empty.style.display = 'none';

    const activeId = this.state.activePlanId;
    const badge = (txt, cls='') => `<span class="crawler-badge ${cls}" style="margin-left:6px;">${this.escapeHtml(txt)}</span>`;

    box.innerHTML = plans.map(p => {
      const isActive = activeId && String(p.id) === String(activeId);
      const enabled = (p.enabled !== false);
      const src = Array.isArray(p.sources) ? p.sources : [];
      const sec = (p.sections && typeof p.sections === 'object') ? p.sections : {};
      const srcTxt = src.join(', ') || '—';
      let secTxt = '';
      if (src.includes('sehuatang')) {
        const ss = Array.isArray(sec.sehuatang) ? sec.sehuatang : [];
        secTxt = ss.length ? ss.slice(0, 6).join('、') + (ss.length > 6 ? ` 等${ss.length}项` : '') : '默认板块';
      }
      const cronTxt = p.cron_enabled ? (p.cron_expr || '') : '—';
      const lastAt = p.last_run_at || '';
      const lastAtFmt = lastAt ? this.fmtTs(lastAt, { withYear: true }) : '';
      const sum = (p.last_run_summary && typeof p.last_run_summary === 'object') ? p.last_run_summary : {};
      const sumParts = [];
      if (typeof sum.saved === 'number') sumParts.push(`保存:${sum.saved}`);
      if (typeof sum.errors === 'number' && sum.errors) sumParts.push(`错误:${sum.errors}`);
      if (typeof sum.jobs_failed === 'number' && sum.jobs_failed) sumParts.push(`失败:${sum.jobs_failed}`);
      const lastSummaryTxt = sumParts.length ? sumParts.join(' · ') : '';

      const titleBadges = [
        isActive ? badge('当前', 'new') : '',
        (!enabled) ? badge('停用', 'warn') : '',
        p.cron_enabled ? badge('定时', 'ok') : '',
      ].join('');

      const btnRun = `<button class="hotlist-btn hotlist-btn-primary" data-action="crawler-run-plan-once" data-plan-id="${this.escapeAttr(p.id)}">运行一次</button>`;
      const btnApply = isActive ? '' : `<button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-apply-plan" data-plan-id="${this.escapeAttr(p.id)}">设为当前</button>`;

      const more = `
        <details class="crawler-more">
          <summary title="更多操作">⋯</summary>
          <div class="crawler-more-menu">
            <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-view-runs-for-plan" data-plan-id="${this.escapeAttr(p.id)}">查看记录</button>
            <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-open-plan-modal" data-plan-id="${this.escapeAttr(p.id)}">编辑</button>
            <button class="hotlist-btn hotlist-btn-danger" data-action="crawler-delete-plan" data-plan-id="${this.escapeAttr(p.id)}">删除</button>
          </div>
        </details>
      `;

      return `
        <div class="crawler-glass-card" style="margin: 10px 0; padding: 12px;">
          <div style="display:flex; justify-content:space-between; gap:10px; align-items:flex-start;">
            <div style="min-width:0;">
              <div style="font-weight:700; font-size:15px;">${this.escapeHtml(p.name || '未命名')}${titleBadges}</div>
              <div class="crawler-muted" style="margin-top:6px; line-height:1.6;">
                <div>来源：${this.escapeHtml(srcTxt)}</div>
                ${secTxt ? `<div>板块：${this.escapeHtml(secTxt)}</div>` : ''}
                <div>定时：${this.escapeHtml(cronTxt || '—')}</div>
                ${lastAtFmt ? `<div>最近：${this.escapeHtml(lastAtFmt)}${lastSummaryTxt ? (' · ' + this.escapeHtml(lastSummaryTxt)) : ''}</div>` : ''}
              </div>
            </div>
            <div class="crawler-plan-actions">
              <div class="crawler-plan-primary-actions">
                ${btnRun}
                ${btnApply}
              </div>
              ${more}
            </div>
          </div>
        </div>
      `;
    }).join('');
  },

  openPlanModal(planId='') {
    const modal = document.getElementById('planModal');
    if (!modal) return;
    const title = document.getElementById('planModalTitle');
    const id = String(planId || '').trim();
    const plans = this.state.plans || [];
    const p = id ? plans.find(x => String(x.id) === id) : null;

    document.getElementById('planId').value = p ? (p.id || '') : '';
    document.getElementById('planName').value = p ? (p.name || '') : '';
    document.getElementById('planEnabled').checked = p ? (p.enabled !== false) : true;
    document.getElementById('planCronEnabled').checked = p ? !!p.cron_enabled : false;
    document.getElementById('planCronExpr').value = p ? (p.cron_expr || '0 3 * * *') : '0 3 * * *';
    document.getElementById('planDiscoverMode').value = p ? (p.discover_mode || 'stop_tid') : 'stop_tid';
    document.getElementById('planPageLimit').value = p ? String(p.page_limit || 9) : '9';

    if (title) title.textContent = p ? '编辑计划' : '新建计划';

    // Populate selects from meta
    this.populatePlanSelectors(p);
    modal.classList.add('show');
  },

  closePlanModal() {
    const modal = document.getElementById('planModal');
    if (modal) modal.classList.remove('show');
  },

  populatePlanSelectors(plan=null) {
    const meta = this.state.meta || {};
    const sourcesMeta = meta?.sources || [];

    const elSrc = document.getElementById('planSource');
    const elSec = document.getElementById('planSection');
    if (!elSrc || !elSec) return;

    // sources
    elSrc.innerHTML = '';
    (Array.isArray(sourcesMeta) ? sourcesMeta : []).forEach(s => {
      const id = (typeof s === 'string') ? s : (s.id || '');
      const label = (typeof s === 'string') ? s : (s.label || s.id || '');
      if (!id) return;
      const opt = document.createElement('option');
      opt.value = id;
      opt.textContent = (label && label !== id) ? `${label} (${id})` : id;
      elSrc.appendChild(opt);
    });

    const curSources = plan && Array.isArray(plan.sources) && plan.sources.length ? plan.sources : ['sehuatang'];
    Array.from(elSrc.options || []).forEach(op => { op.selected = curSources.includes(op.value); });

    this.onPlanSourceChange();

    // preselect sections
    const wanted = new Set();
    const secBy = (plan && plan.sections && typeof plan.sections === 'object') ? plan.sections : {};
    Object.keys(secBy || {}).forEach(src => {
      (secBy[src] || []).forEach(sec => wanted.add(`${src}::${sec}`));
    });
    Array.from(elSec.options || []).forEach(op => { op.selected = wanted.has(op.value); });

    this._updatePickerTextFromSelect('planSource', 'planSourceText', 3);
    this._updatePickerTextFromSelect('planSection', 'planSectionText', 2);
  },

  onPlanSourceChange() {
    const meta = this.state.meta || {};
    const sectionsBySource = meta?.sections_by_source || {};
    const elSrc = document.getElementById('planSource');
    const elSec = document.getElementById('planSection');
    if (!elSrc || !elSec) return;
    const picked = Array.from(elSrc.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    elSec.innerHTML = '';
    picked.forEach(src => {
      let secs = sectionsBySource[src] || [];
      if (src === 'sehuatang' && (!secs || !secs.length)) secs = CRAWLER_DEFAULT_SECTIONS;
      secs.forEach(sec => {
        const opt = document.createElement('option');
        opt.value = `${src}::${sec}`;
        opt.textContent = `${src} / ${sec}`;
        elSec.appendChild(opt);
      });
    });
    this._updatePickerTextFromSelect('planSource', 'planSourceText', 3);
    this._updatePickerTextFromSelect('planSection', 'planSectionText', 2);
  },

  async validatePlanCron() {
    try {
      const expr = (document.getElementById('planCronExpr')?.value || '').trim();
      const r = await CrawlerAPI.validateCron(expr);
      const n = this.normalizeApiResp(r);
      const runs = (n.data && n.data.next_runs) ? n.data.next_runs.join(' | ') : ((r && r.next_runs) ? r.next_runs.join(' | ') : '');
      const hint = document.getElementById('planCronHint');
      if (hint) hint.textContent = runs ? ('下次运行：' + runs) : 'Cron 合法';
      this.toast('Cron 合法', 'success');
    } catch (e) {
      const hint = document.getElementById('planCronHint');
      if (hint) hint.textContent = 'Cron 无效';
      this.toast('Cron 无效：请检查表达式格式', 'error');
    }
  },

  async savePlan() {
    const id = (document.getElementById('planId').value || '').trim();
    const name = (document.getElementById('planName').value || '').trim();
    const enabled = !!document.getElementById('planEnabled').checked;
    const cron_enabled = !!document.getElementById('planCronEnabled').checked;
    const cron_expr = (document.getElementById('planCronExpr').value || '').trim() || '0 3 * * *';
    const discover_mode = (document.getElementById('planDiscoverMode').value || 'stop_tid').trim();
    const page_limit = parseInt((document.getElementById('planPageLimit').value || '9'), 10) || 9;

    const srcSel = document.getElementById('planSource');
    const secSel = document.getElementById('planSection');
    const sources = Array.from(srcSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    if (!sources.length) { this.toast('请选择至少 1 个来源', 'warn'); return; }

    const secVals = Array.from(secSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    const sections = {};
    secVals.forEach(v => {
      const parts = v.split('::');
      const src = (parts[0] || '').trim();
      const sec = (parts.slice(1).join('::') || '').trim();
      if (!src || !sec) return;
      if (!sections[src]) sections[src] = [];
      if (!sections[src].includes(sec)) sections[src].push(sec);
    });

    const payload = { name, enabled, sources, sections, discover_mode, page_limit, cron_enabled, cron_expr };
    try {
      if (id) {
        await CrawlerAPI.updatePlan(id, payload);
        this.toast('已保存', 'success');
      } else {
        await CrawlerAPI.createPlan(payload);
        this.toast('已创建', 'success');
      }
      this.closePlanModal();
      this.refreshPlans();
    } catch (e) {
      console.error(e);
      this.toast('保存失败：请检查数据库连接/权限', 'error');
    }
  },

  async applyPlan(id) {
    try {
      await CrawlerAPI.applyPlan(id);
      this.toast('已设为当前执行计划', 'success');
      this.pushActivity('计划：设为当前');
      this.refreshPlans();
    } catch (e) {
      console.error(e);
      this.toast('操作失败：请检查数据库连接/权限', 'error');
    }
  },

  async deletePlan(id) {
    if (!confirm('确认删除该计划？')) return;
    try {
      await CrawlerAPI.deletePlan(id);
      this.toast('已删除', 'success');
      this.pushActivity('计划：删除');
      this.refreshPlans();
    } catch (e) {
      console.error(e);
      this.toast('删除失败', 'error');
    }
  },

  async saveSubscription() {
    const id = (document.getElementById('subId').value || '').trim();

    const srcSel = document.getElementById('subSource');
    const secSel = document.getElementById('subSection');
    const keywordsRaw = (document.getElementById('subKeywords').value || '').trim();
    // multi-deliver
    const deliver_targets = [];
    if (this.getChecked('subDeliver115')) deliver_targets.push('115');
    if (this.getChecked('subDeliverCD2')) deliver_targets.push('cd2');
    if (!deliver_targets.length) {
      this.toast('至少勾选一个投递目标（115 或 CD2）', 'warn');
      return;
    }
    const save_paths = {
      '115': this.getVal('subSavePath115'),
      'cd2': this.getVal('subSavePathCD2'),
    };
    // backward fields: pick the first target as primary
    const deliver_to = deliver_targets[0];
    const save_path = (save_paths[deliver_to] || '').trim();
    const enabled = !!document.getElementById('subEnabled').checked;

    const sources = Array.from(srcSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    if (!sources.length) {
      this.toast('请选择至少 1 个来源', 'warn');
      return;
    }

    const secVals = Array.from(secSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    if (!secVals.length) {
      this.toast('请选择至少 1 个板块', 'warn');
      return;
    }

    // sections_by_source: {source:[section,...]}
    const sections_by_source = {};
    secVals.forEach(v => {
      const parts = v.split('::');
      const src = (parts[0] || '').trim();
      const sec = (parts.slice(1).join('::') || '').trim();
      if (!src || !sec) return;
      if (!sections_by_source[src]) sections_by_source[src] = [];
      if (!sections_by_source[src].includes(sec)) sections_by_source[src].push(sec);
    });

    // Ensure every selected source has at least one section: fallback to first known section.
    const meta = this.state.meta || {};
    const metaSec = meta.sections_by_source || {};
    sources.forEach(src => {
      if (sections_by_source[src] && sections_by_source[src].length) return;
      const list = (metaSec[src] && metaSec[src].length) ? metaSec[src] : CRAWLER_DEFAULT_SECTIONS;
      if (list.length) sections_by_source[src] = [list[0]];
    });

    const keywords = keywordsRaw ? keywordsRaw.split(',').map(x=>x.trim()).filter(Boolean) : [];

    const name = (document.getElementById('subName')?.value || '').trim();
    const notify_enabled = !!document.getElementById('subNotifyEnabled')?.checked;
    const payload = { name, sources, sections_by_source, keywords, deliver_targets, save_paths, deliver_to, save_path, notify_enabled, is_enabled: enabled };

    try {
      if (id) {
        await CrawlerAPI.updateSubscription(id, payload);
        this.toast('已保存', 'success');
        this.pushActivity('订阅：更新');
      } else {
        await CrawlerAPI.createSubscription(payload);
        this.toast('已创建', 'success');
        this.pushActivity('订阅：新增');
      }
      this.closeSubModal();
      this.refreshSubs();
    } catch (e) {
      this.toast('保存失败', 'error');
    }
  },

  /* ===== Tasks ===== */
  async refreshTasks(reset=false) {
    // 兼容：部分管理页模板可能不包含“任务队列”区域（只保留内容墙/订阅/配置）。
    // 若 DOM 缺失，则不请求接口，避免空指针报错。
    const tb0 = document.getElementById('tasksTbody');
    const empty0 = document.getElementById('tasksEmpty');
    const count0 = document.getElementById('tasksCount');
    if (!tb0 && !empty0 && !count0) return;

    if (reset) this.state.tasksOffset = 0;
    const limit = this.state.tasksLimit || 50;
    const offset = this.state.tasksOffset || 0;

    const deliver_to = document.getElementById('taskFilterDeliverTo')?.value || '';
    const status = document.getElementById('taskFilterStatus')?.value || '';

    const params = { limit, offset };
    if (deliver_to) params.deliver_to = deliver_to;
    if (status) params.status = status;

    try {
      const data = await CrawlerAPI.listTasks(params);
      let tasks = (data && (data.data ?? data.tasks)) ?? [];
      // tolerate backend shapes: {data:{items:[]}} / {data:{rows:[]}} etc.
      if (tasks && !Array.isArray(tasks)) tasks = tasks.items || tasks.rows || tasks.data || [];
      if (!Array.isArray(tasks)) tasks = [];
      this.renderTasksTable(tasks);
      const countEl = document.getElementById('tasksCount');
      if (countEl) {
        const start = tasks.length ? (offset + 1) : 0;
        const end = tasks.length ? (offset + tasks.length) : 0;
        countEl.textContent = `显示 ${start}-${end}（本页 ${tasks.length} 条）`;
      }
      const emptyEl = document.getElementById('tasksEmpty');
      if (emptyEl) emptyEl.style.display = tasks.length ? 'none' : '';

      // pager (best-effort)
      try {
        const prevBtn = document.getElementById('tasksPrev');
        const nextBtn = document.getElementById('tasksNext');
        if (prevBtn) prevBtn.disabled = offset <= 0;
        if (nextBtn) nextBtn.disabled = tasks.length < limit;
      } catch (e) {}
    } catch (e) {
      console.warn('refreshTasks failed', e);
      if (document.getElementById('tasksTbody')) this.toast('加载任务失败', 'error');
    }
  },

  renderTasksTable(tasks) {
    const tb = document.getElementById('tasksTbody');
    const cards = document.getElementById('tasksCards');
    if (!tb && !cards) return;

    const arr = Array.isArray(tasks) ? tasks : [];

    const short = (s) => {
      const v = String(s || '');
      if (!v) return '-';
      return v.length > 10 ? (v.slice(0, 8) + '…') : v;
    };

    // ---- desktop table ----
    if (tb) {
      tb.innerHTML = arr.map(t => {
        const idRaw = String(t.id || t.task_id || '');
        const idShort = this.escapeHtml(short(idRaw));

        const itemId = String(t.item_id || '');
        let itemTitle = '';
        try {
          const meta = t.meta || {};
          if (meta && typeof meta === 'object' && Array.isArray(meta.candidates) && meta.candidates.length) {
            itemTitle = String(meta.candidates[0]?.title || '') || '';
          }
        } catch (e) {}
        const itemShow = this.escapeHtml(itemTitle || itemId || '-');
        const itemIdShow = this.escapeHtml(itemId || '-');

        const deliver = this.escapeHtml(String(t.deliver_to || '-'));
        const stRaw = String(t.status || '');
        let stBadge = stRaw || '-';
        if (stRaw === 'submitted') stBadge = '已受理';
        if (stRaw === 'success') stBadge = '成功';
        if (stRaw === 'failed') stBadge = '失败';
        if (stRaw === 'pending') stBadge = '排队中';
        if (stRaw === 'running') stBadge = '提交中';

        const remoteStatus = this.escapeHtml(String(t.remote_status || ''));
        const attempt = (t.attempt ?? '');
        const maxAttempt = (t.max_attempt ?? '');
        const attemptTxt = (attempt !== '' && maxAttempt !== '') ? ` · ${this.escapeHtml(String(attempt))}/${this.escapeHtml(String(maxAttempt))}` : '';

        const errFull = String(t.last_error || t.remote_error_msg || t.remote_error_code || t.error || '');
        const err = this.escapeHtml(this.summarizeError(errFull, 140));

        const created = this.escapeHtml(this.fmtTs(t.created_at || t.updated_at || '-', { withYear: true }));
        const scanIdRaw = String(t.scan_id || '');
        const scanShort = this.escapeHtml(short(scanIdRaw));

        const canRetry = (stRaw !== 'success');
        const retryBtn = `<button class="hotlist-btn hotlist-btn-secondary" ${canRetry ? '' : 'disabled'} data-action="crawler-retry-task" data-task-id="${this.escapeAttr(idRaw)}">重试</button>`;

        return `
          <tr>
            <td title="${this.escapeAttr(idRaw)}"><code style="cursor:pointer;" data-action="crawler-copy-text" data-text="${this.escapeAttr(idRaw)}">${idShort}</code></td>
            <td title="${this.escapeAttr(itemId)}">
              <div style="display:flex;flex-direction:column;gap:2px;">
                <div>${itemShow}</div>
                <div class="crawler-muted" style="font-size:12px;">${itemIdShow}</div>
              </div>
            </td>
            <td>${deliver}</td>
            <td>${this.escapeHtml(stBadge)}<div class="crawler-muted" style="font-size:12px;">${remoteStatus}${attemptTxt}</div></td>
            <td title="${this.escapeAttr(errFull)}">${err || '-'}</td>
            <td>${created}</td>
            <td title="${this.escapeAttr(scanIdRaw)}">${scanIdRaw ? `<code style="cursor:pointer;" data-action="crawler-copy-text" data-text="${this.escapeAttr(scanIdRaw)}">${scanShort}</code>` : '-'}</td>
            <td style="white-space:nowrap;">${retryBtn}</td>
          </tr>
        `;
      }).join('');
    }

    // ---- mobile cards ----
    if (cards) {
      cards.innerHTML = arr.map((t, idx) => {
        const idRaw = String(t.id || t.task_id || '');
        const domId = this.safeDomId(idRaw || ('idx_' + idx));
        const errElId = `taskerr_${domId}`;

        const itemId = String(t.item_id || '');
        let itemTitle = '';
        try {
          const meta = t.meta || {};
          if (meta && typeof meta === 'object' && Array.isArray(meta.candidates) && meta.candidates.length) {
            itemTitle = String(meta.candidates[0]?.title || '') || '';
          }
        } catch (e) {}

        const deliver = this.escapeHtml(String(t.deliver_to || '-'));
        const stRaw = String(t.status || '');
        let stBadge = stRaw || '-';
        if (stRaw === 'submitted') stBadge = '已受理';
        if (stRaw === 'success') stBadge = '成功';
        if (stRaw === 'failed') stBadge = '失败';
        if (stRaw === 'pending') stBadge = '排队中';
        if (stRaw === 'running') stBadge = '提交中';

        const created = this.escapeHtml(this.fmtTs(t.created_at || t.updated_at || '-', { withYear: true }));
        const scanIdRaw = String(t.scan_id || '');
        const scanShort = this.escapeHtml(short(scanIdRaw));

        const errFull = String(t.last_error || t.remote_error_msg || t.remote_error_code || t.error || '');
        const errPreview = this.escapeHtml(this.summarizeError(errFull, 120));
        const errHtml = this.escapeHtml(errFull || '-');

        const canRetry = (stRaw !== 'success');

        return `
          <div class="crawler-card-item">
            <div class="crawler-card-head">
              <div style="min-width:0;">
                <div class="crawler-card-title">${this.escapeHtml(itemTitle || itemId || '任务')}</div>
                <div class="crawler-card-sub">
                  <code style="cursor:pointer;" data-action="crawler-copy-text" data-text="${this.escapeAttr(idRaw)}">${this.escapeHtml(short(idRaw))}</code>
                  · ${this.escapeHtml(stBadge)} · 目标：${deliver}
                </div>
              </div>
              <div style="display:flex; gap:8px; align-items:flex-start;">
                <button class="hotlist-btn hotlist-btn-secondary" ${canRetry ? '' : 'disabled'} data-action="crawler-retry-task" data-task-id="${this.escapeAttr(idRaw)}">重试</button>
              </div>
            </div>
            <div class="crawler-card-kv">
              <div class="k">创建</div><div class="v">${created}</div>
              <div class="k">扫描ID</div><div class="v">${scanIdRaw ? `<code style="cursor:pointer;" data-action="crawler-copy-text" data-text="${this.escapeAttr(scanIdRaw)}">${scanShort}</code>` : '-'}</div>
              <div class="k">原因</div><div class="v crawler-clamp-2">${errPreview}</div>
            </div>
            <details class="crawler-details" style="margin-top:10px;">
              <summary>展开完整原因</summary>
              <pre id="${this.escapeAttr(errElId)}" class="crawler-pre">${errHtml}</pre>
              <div class="crawler-card-actions">
                <button class="hotlist-btn hotlist-btn-secondary" data-action="crawler-copy-element-text" data-element-id="${this.escapeAttr(errElId)}" data-message="已复制错误">复制错误</button>
              </div>
            </details>
          </div>
        `;
      }).join('') || '<div class="crawler-empty">暂无投递任务。</div>';
    }
  },

  async retryTask(id) {
    try {
      await CrawlerAPI.retryTask(id);
      this.toast('已重试', 'success');
      this.pushActivity('任务：重试 ' + id);
      this.refreshTasks();
    } catch (e) {
      this.toast('重试失败', 'error');
    }
  },

  async retryAllFailed() {
    try {
      await CrawlerAPI.retryFailed();
      this.toast('已触发重试', 'success');
      this.pushActivity('任务：重试全部失败');
      this.refreshTasks();
    } catch (e) {
      this.toast('操作失败', 'error');
    }
  },

  // Alias for template buttons (PR3 deliveries tab)
  async retryFailedTasks() { return this.retryAllFailed(); },

  tasksPrev() {
    const step = this.state.tasksLimit || 50;
    this.state.tasksOffset = Math.max(0, (this.state.tasksOffset || 0) - step);
    this.refreshTasks(false);
  },

  tasksNext() {
    const step = this.state.tasksLimit || 50;
    this.state.tasksOffset = (this.state.tasksOffset || 0) + step;
    this.refreshTasks(false);
  },


  /* ===== Config ===== */
  async refreshConfig() {
    try {
      const resp = await CrawlerAPI.getConfig();
      // If backend uses an envelope and indicates failure (but still returns 200),
      // do NOT overwrite the form with empty/default values.
      if (resp && typeof resp === 'object' && resp.success === false) {
        throw new Error(this.getErrMsg(resp, '加载配置失败'));
      }
      // backend returns envelope: {success, data, error}; keep backward compatible
      const cfg = (resp && typeof resp === 'object' && resp.data !== undefined) ? resp.data : resp;
      this.state.config = cfg;
      this.fillConfigForm(cfg);

      // Defaults for quick deliver
      this.state.defaults.save115 = cfg?.deliver_defaults?.save_path_115 || cfg?.deliver_defaults?.default_save_path || '';
      this.state.defaults.saveCD2 = cfg?.deliver_defaults?.save_path_cd2 || cfg?.deliver_defaults?.default_save_path || '';

      this.pushActivity('投递配置：已加载');
      return cfg;
    } catch (e) {
      this.toast('加载配置失败', 'error');
    }
  },

  fillConfigForm(cfg) {
    // 配置页：只保留投递相关（不显示并发/crawler_enabled/定时/超时重试）
    const webAccess = cfg?.crawler?.web_access || {};
    const browser = cfg?.browser || {};
    this.setChecked('cfg_web_access_enabled', (webAccess?.enabled ?? true) ? true : false);
    this.setVal('cfg_browser_type', browser?.type ?? webAccess?.browser_type ?? 'chromium');
    this.setVal('cfg_web_access_timeout_s', webAccess?.timeout_s ?? 25);
    this.setVal('cfg_web_access_max_attempts', webAccess?.max_attempts ?? 2);
    this.setVal('cfg_web_access_session_ttl_s', webAccess?.session_ttl_s ?? 43200);
    this.setChecked('cfg_web_access_preheat_enabled', (webAccess?.preheat_enabled ?? false) ? true : false);
    this.setVal('cfg_web_access_preheat_interval_s', webAccess?.preheat_interval_s ?? 900);
    this.setVal('cfg_circuit_fail_threshold', webAccess?.circuit_fail_threshold ?? 4);
    this.setVal('cfg_circuit_cool_down_s', webAccess?.circuit_cool_down_s ?? 60);
    this.setVal('cfg_circuit_cool_down_jitter_s', webAccess?.circuit_cool_down_jitter_s ?? 30);
    // Restore enabled toggles (otherwise refresh always shows them off)
    this.setChecked('cfg_115_enabled', !!cfg?.deliver_115?.enabled);
    this.setVal('cfg_115_save_path', cfg?.deliver_115?.save_path ?? '');
    const __cd2 = cd2SplitUrl(cfg?.deliver_cd2?.base_url ?? cfg?.deliver_cd2?.url ?? '');
    this.setVal('cfg_cd2_scheme', __cd2.scheme);
    this.setVal('cfg_cd2_host', __cd2.host);
    this.setVal('cfg_cd2_mode', (cfg?.deliver_cd2?.mode ?? 'cloudapi'));
    this.setVal('cfg_cd2_username', cfg?.deliver_cd2?.username ?? '');
    this.setVal('cfg_cd2_password', cfg?.deliver_cd2?.password ?? '');
    this.setVal('cfg_cd2_grpc_addr', cfg?.deliver_cd2?.grpc_addr ?? '');
    this.setVal('cfg_cd2_token', cfg?.deliver_cd2?.token ?? cfg?.deliver_cd2?.api_key ?? '');
    this.setVal('cfg_cd2_cloud_name', cfg?.deliver_cd2?.cloud_name ?? cfg?.deliver_cd2?.cloudName ?? '');
    this.setVal('cfg_cd2_cloud_account_id', cfg?.deliver_cd2?.cloud_account_id ?? cfg?.deliver_cd2?.cloudAccountId ?? '');
    this.setChecked('cfg_cd2_auto_mkdir', (cfg?.deliver_cd2?.auto_mkdir ?? true));
    this.setVal('cfg_cd2_save_path', cfg?.deliver_cd2?.save_path ?? '');
    this.setChecked('cfg_cd2_enabled', !!cfg?.deliver_cd2?.enabled);
    // Delivery result notifications (global switch: 115 + CD2)
    this.setChecked('cfg_deliver_notify_enabled', (cfg?.deliver?.notify_enabled ?? cfg?.deliver_cd2?.notify_enabled ?? true) ? true : false);
    this.onCD2ModeChange();
  },

  _fillSelectOptions(el, items) {
    el.innerHTML = '';
    (items || []).forEach(x => {
      const opt = document.createElement('option');
      opt.value = x;
      opt.textContent = x;
      el.appendChild(opt);
    });
  },

  collectConfigPatch(section) {
    // return small patch; backend merges with existing overrides.
    if (section === 'base') {
      return {
        crawler: {
          enabled: this.getChecked('cfg_enabled'),
          http_concurrency: this.getInt('cfg_http_concurrency'),
          poll_interval_ms: this.getInt('cfg_poll_interval_ms'),
        },
        deliver_defaults: {
          dedup_strategy: this.getVal('cfg_dedup'),
          default_deliver: this.getVal('cfg_default_deliver'),
        }
      };
    }
    if (section === 'net') {
      return { network: {
        user_agent: this.getVal('cfg_user_agent'),
        proxy_url: this.getVal('cfg_proxy_url'),
        timeout_s: this.getInt('cfg_timeout_s'),
      }};
    }

    if (section === 'web_access') {
      const circuitFailThreshold = this.getInt('cfg_circuit_fail_threshold');
      const circuitCoolDownS = this.getFloat('cfg_circuit_cool_down_s');
      const circuitCoolDownJitterS = this.getFloat('cfg_circuit_cool_down_jitter_s');
      const webAccessTimeout = this.getFloat('cfg_web_access_timeout_s');
      const webAccessMaxAttempts = this.getInt('cfg_web_access_max_attempts');
      const webAccessSessionTtl = this.getFloat('cfg_web_access_session_ttl_s');
      const webAccessPreheatInterval = this.getFloat('cfg_web_access_preheat_interval_s');
      const browserType = (this.getVal('cfg_browser_type') || 'chromium').trim().toLowerCase() || 'chromium';
      const webAccess = {
        enabled: this.getChecked('cfg_web_access_enabled'),
        timeout_s: Math.max(3, Number.isFinite(webAccessTimeout) ? webAccessTimeout : 25),
        max_attempts: Math.max(1, Number.isFinite(webAccessMaxAttempts) ? webAccessMaxAttempts : 2),
        session_ttl_s: Math.max(60, Number.isFinite(webAccessSessionTtl) ? webAccessSessionTtl : 43200),
        preheat_enabled: this.getChecked('cfg_web_access_preheat_enabled'),
        preheat_interval_s: Math.max(30, Number.isFinite(webAccessPreheatInterval) ? webAccessPreheatInterval : 900),
        circuit_fail_threshold: Math.max(1, Number.isFinite(circuitFailThreshold) ? circuitFailThreshold : 4),
        circuit_cool_down_s: Math.max(1, Number.isFinite(circuitCoolDownS) ? circuitCoolDownS : 60),
        circuit_cool_down_jitter_s: Math.max(0, Number.isFinite(circuitCoolDownJitterS) ? circuitCoolDownJitterS : 30),
      };
      return {
        crawler: {
          web_access: webAccess,
        },
        browser: {
          type: (browserType === 'firefox') ? 'firefox' : 'chromium',
        },
      };
    }

    // 新版：配置页只保留投递相关
    if (section === 'deliver') {
      const save115 = this.getVal('cfg_115_save_path') || '';
      const saveCD2 = this.getVal('cfg_cd2_save_path') || '';
      return {
        deliver: {
          notify_enabled: this.getChecked('cfg_deliver_notify_enabled'),
        },
        deliver_115: {
          enabled: this.getChecked('cfg_115_enabled'),
          save_path: save115,
        },
        deliver_cd2: {
          enabled: this.getChecked('cfg_cd2_enabled'),
          mode: (this.getVal('cfg_cd2_mode') || 'cloudapi').trim() || 'cloudapi',
          base_url: (function(){ try { return cd2JoinUrl(this.getVal('cfg_cd2_scheme'), this.getVal('cfg_cd2_host')); } catch(_e){ return ''; } }).call(this),
          username: (function(){const m=(this.getVal('cfg_cd2_mode')||'cloudapi'); return (m==='grpc')?'':(this.getVal('cfg_cd2_username')||'').trim();}).call(this),
          password: (function(){const m=(this.getVal('cfg_cd2_mode')||'cloudapi'); return (m==='grpc')?'':(this.getVal('cfg_cd2_password')||'').trim();}).call(this),
          grpc_addr: (this.getVal('cfg_cd2_grpc_addr') || '').trim(),
          token: (this.getVal('cfg_cd2_token') || '').trim(),
          cloud_name: (this.getVal('cfg_cd2_cloud_name') || '').trim(),
          cloud_account_id: (this.getVal('cfg_cd2_cloud_account_id') || '').trim(),
          auto_mkdir: this.getChecked('cfg_cd2_auto_mkdir'),
          save_path: saveCD2,
        },
        deliver_defaults: {
          save_path_115: save115,
          save_path_cd2: saveCD2,
        },
      };
    }
    if (section === 'c115') {
      return { deliver_115: {
        enabled: this.getChecked('cfg_115_enabled'),
        save_path: this.getVal('cfg_115_save_path') || '',
      }, deliver_defaults: { save_path_115: this.getVal('cfg_115_save_path') || '' }};
    }
    if (section === 'cd2') {
      let base_url = '';
      try { base_url = cd2JoinUrl(this.getVal('cfg_cd2_scheme'), this.getVal('cfg_cd2_host')); } catch (_e) { base_url = ''; }
      return { deliver_cd2: {
        enabled: this.getChecked('cfg_cd2_enabled'),
        mode: (this.getVal('cfg_cd2_mode') || 'cloudapi').trim() || 'cloudapi',
        base_url: base_url,
        username: (function(){const m=(this.getVal('cfg_cd2_mode')||'cloudapi'); return (m==='grpc')?'':(this.getVal('cfg_cd2_username')||'').trim();}).call(this),
        password: (function(){const m=(this.getVal('cfg_cd2_mode')||'cloudapi'); return (m==='grpc')?'':(this.getVal('cfg_cd2_password')||'').trim();}).call(this),
        grpc_addr: (this.getVal('cfg_cd2_grpc_addr') || '').trim(),
        token: (this.getVal('cfg_cd2_token') || '').trim(),
        cloud_name: (this.getVal('cfg_cd2_cloud_name') || '').trim(),
        cloud_account_id: (this.getVal('cfg_cd2_cloud_account_id') || '').trim(),
        auto_mkdir: this.getChecked('cfg_cd2_auto_mkdir'),
        save_path: this.getVal('cfg_cd2_save_path'),
      }, deliver_defaults: { save_path_cd2: this.getVal('cfg_cd2_save_path') }};
    }
    if (section === 'rank') {
      return { ranking_policy_overrides: {
        mul_subtitle: parseFloat(this.getVal('cfg_rank_mul_subtitle') || '1.2'),
        mul_uncensored: parseFloat(this.getVal('cfg_rank_mul_uncensored') || '1.2'),
        mul_resolution: parseFloat(this.getVal('cfg_rank_mul_resolution') || '1.0'),
      }};
    }
    if (section === 'adv') {
      return { advanced: {
        queue_max: this.getInt('cfg_queue_max'),
        delivery_concurrency: this.getInt('cfg_delivery_concurrency'),
        failed_keep_days: this.getInt('cfg_failed_keep_days'),
        success_keep_days: this.getInt('cfg_success_keep_days'),
        log_level: this.getVal('cfg_log_level'),
      }};
    }
    return {};
  },

  async saveConfigSection(section) {
    try {
      const patch = this.collectConfigPatch(section);
      // --- front-end validation for deliver modes ---
      if (section === 'deliver') {
        const cd2 = patch?.deliver_cd2 || patch?.deliver_cd2 || null;
        const deliver = patch?.deliver || null;
        // only validate when cd2 enabled (or in patch explicitly)
        const cd2Enabled = (cd2 && typeof cd2.enabled === 'boolean') ? cd2.enabled : this.getChecked('cfg_cd2_enabled');
        const mode = (cd2 && cd2.mode) ? String(cd2.mode) : (this.getVal('cfg_cd2_mode') || 'cloudapi');
        if (cd2Enabled) {
          if (mode === 'grpc') {
            const tok = (cd2 && cd2.token !== undefined) ? String(cd2.token).trim() : (this.getVal('cfg_cd2_token') || '').trim();
            if (!tok) throw new Error('gRPC 模式：CD2 Token 必填');
          } else {
            const u = (cd2 && cd2.username !== undefined) ? String(cd2.username).trim() : (this.getVal('cfg_cd2_username') || '').trim();
            const p = (cd2 && cd2.password !== undefined) ? String(cd2.password).trim() : (this.getVal('cfg_cd2_password') || '').trim();
            if (!u || !p) throw new Error('CloudAPI 模式：CD2 用户名/密码必填');
          }
        }
      }

      const resp = await CrawlerAPI.saveConfig(patch);
      if (resp && typeof resp === 'object' && resp.success === false) {
        throw new Error(this.getErrMsg(resp, '保存失败'));
      }
      // backend returns envelope: {success, data, error}
      const cfg = (resp && typeof resp === 'object' && resp.data !== undefined) ? resp.data : resp;
      this.state.config = cfg;
      // IMPORTANT: do NOT reset/clear the form; always refill from merged config
      this.fillConfigForm(cfg);
      this.toast('已保存', 'success');
      const _lbl = (section === 'cron')
        ? '任务配置'
        : (section === 'web_access')
          ? 'Web Access 配置'
          : (section === 'deliver')
            ? '投递配置'
            : '配置';
      this.pushActivity(_lbl + '：已保存');
      // refresh status badges too
      this.refreshStatus();
      // update defaults for deliver
      this.state.defaults.save115 = cfg?.deliver_defaults?.save_path_115 || '';
      this.state.defaults.saveCD2 = cfg?.deliver_defaults?.save_path_cd2 || '';
    } catch (e) {
      console.warn('saveConfigSection failed', e);
      this.toast((e && e.message) ? e.message : '保存失败', 'error');
    }
  },

  resetConfigSection(section) {
    // reset from loaded config
    if (!this.state.config) return;
    this.fillConfigForm(this.state.config);
    this.toast('已重置（未保存）', 'info');
  },

  togglePass(id) {
    const el = document.getElementById(id);
    if (!el) return;
    el.type = (el.type === 'password') ? 'text' : 'password';
  },

  onCD2ModeChange() {
    const mode = (this.getVal('cfg_cd2_mode') || 'cloudapi');
    const isGrpc = (mode === 'grpc');
    const rowUser = document.getElementById('cfgCd2UserRow');
    const rowPass = document.getElementById('cfgCd2PassRow');
    const rowTok  = document.getElementById('cfgCd2TokenRow');
    const rowCloud = document.getElementById('cfgCd2CloudNameRow');
    const rowCloudAcc = document.getElementById('cfgCd2CloudAccountRow');

    // cloudapi: show username/password, hide token
    // grpc: hide username/password, show token
    if (rowUser) rowUser.style.display = isGrpc ? 'none' : '';
    if (rowPass) rowPass.style.display = isGrpc ? 'none' : '';
    if (rowTok)  rowTok.style.display  = isGrpc ? '' : 'none';
    if (rowCloud) rowCloud.style.display = isGrpc ? '' : 'none';
    if (rowCloudAcc) rowCloudAcc.style.display = isGrpc ? '' : 'none';

    // required fields by mode
    const inpUser = document.getElementById('cfg_cd2_username');
    const inpPass = document.getElementById('cfg_cd2_password');
    const inpTok  = document.getElementById('cfg_cd2_token');
    if (inpUser) inpUser.required = !isGrpc;
    if (inpPass) inpPass.required = !isGrpc;
    if (inpTok)  inpTok.required  = isGrpc;
  },

  // test actions
  async test115() {
    try {
      this.toast('● 正在检测 115 登录态…', 'info');
      const r = await CrawlerAPI.test115();
      this.toast(r && r.message ? r.message : '115 检测通过', 'success');
      this.pushActivity('测试：115 OK');
    } catch (e) {
      console.error(e);
      this.toast('115 检测失败：请检查 CLOUD115_COOKIE 是否可用', 'error');
      this.pushActivity('测试：115 失败');
    }
  },
  async testCD2() {
    try {
      let url = '';
      try { url = cd2JoinUrl(this.getVal('cfg_cd2_scheme'), this.getVal('cfg_cd2_host')); } catch (e) { this.toast('○ ' + e.message, 'warning'); return; }
      const payload = {
        mode: (this.getVal('cfg_cd2_mode') || 'cloudapi'),
        base_url: url,
        username: (this.getVal('cfg_cd2_mode') === 'grpc') ? '' : (this.getVal('cfg_cd2_username') || ''),
        password: (this.getVal('cfg_cd2_mode') === 'grpc') ? '' : (this.getVal('cfg_cd2_password') || ''),
        grpc_addr: (this.getVal('cfg_cd2_grpc_addr') || ''),
        token: (this.getVal('cfg_cd2_token') || ''),
      };
      
      // validation: grpc requires token; cloudapi requires username/password
      if ((payload.mode || 'cloudapi') === 'grpc') {
        if (!String(payload.token || '').trim()) { this.toast('gRPC 模式：CD2 Token 必填', 'error'); return; }
      } else {
        if (!String(payload.username || '').trim() || !String(payload.password || '').trim()) { this.toast('CloudAPI 模式：CD2 用户名/密码必填', 'error'); return; }
      }

this.toast('正在探测 CD2 接口可达性…', 'info');
      const r = await CrawlerAPI.testCD2(payload);
      const msg = (r && r.message) ? r.message : 'CD2 接口可达';
      this.toast(msg, 'success');
      this.pushActivity('测试：CD2 可达');
    } catch (e) {
      console.error(e);
      this.toast('CD2 不可达：请检查 URL/反代/防火墙/API Key', 'error');
      this.pushActivity('测试：CD2 失败');
    }
  },
  async runOnce() {
    try {
      const r = await CrawlerAPI.runOnce();
      const data = (r && r.data) ? r.data : r;
      const n = (data && typeof data === 'object' && ('planned' in data)) ? data.planned : null;
      const runId = (data && typeof data === 'object' && data.run_id) ? data.run_id : '';
      this.toast(`已执行：${runId ? `run=${runId} ` : ''}${n !== null ? `（planned ${n}）` : ''}`,'success');
      this.pushActivity('Cron：立即执行');
      // refresh status/items shortly
      this.debounce('after_run_once', () => { this.refreshStatus(); this.refreshItems(); }, 800);
    } catch (e) {
      console.error(e);
      this.toast('触发失败：crawler 可能未启动或 SQLite 未就绪', 'error');
      this.pushActivity('Cron：立即执行失败');
    }
  },

  // Step2 PR2
  async runPlanOnce(planId) {
    try {
      const r = await CrawlerAPI.runPlanOnce(planId);
      const data = (r && r.data) ? r.data : r;
      const runId = (data && data.run_id) ? data.run_id : '';
      const planned = (data && typeof data.planned === 'number') ? data.planned : null;
      this.toast(`已执行：${runId ? `run=${runId} ` : ''}${planned !== null ? `planned=${planned}` : ''}`,'success');
      this.pushActivity(`计划：运行一次 ${planId}`);
      this.debounce('after_plan_run_once', () => { this.refreshPlans(); this.refreshRuns(); }, 600);
    } catch (e) {
      console.error(e);
      this.toast('运行失败：请检查 crawler/SQLite 是否就绪', 'error');
      this.pushActivity(`计划：运行一次失败 ${planId}`);
    }
  },

  viewRunsForPlan(planId) {
    this.state.runsPlanId = planId || null;
    this.switchTab('runs');
  },

  async refreshRuns() {
    try {
      const params = { limit: '50', offset: '0' };
      if (this.state.runsPlanId) params.plan_id = this.state.runsPlanId;
      const r = await CrawlerAPI.listRuns(params);
      const data = (r && r.data) ? r.data : r;
      const runs = (data && data.runs) ? data.runs : [];
      this.state.runs = Array.isArray(runs) ? runs : [];

      const listEl = document.getElementById('runsList');
      const emptyEl = document.getElementById('runsEmpty');
      if (!listEl || !emptyEl) return;

      if (!this.state.runs.length) {
        emptyEl.style.display = '';
        listEl.innerHTML = '';
        return;
      }
      emptyEl.style.display = 'none';

      listEl.innerHTML = this.state.runs.map(rn => {
        const sum = (rn.summary && typeof rn.summary === 'object') ? rn.summary : {};
        const jobs = (typeof sum.jobs_total === 'number') ? sum.jobs_total : 0;
        const saved = (typeof sum.saved === 'number') ? sum.saved : 0;
        const failed = (typeof sum.jobs_failed === 'number') ? sum.jobs_failed : 0;
        const status = rn.status || 'running';
        const started = rn.started_at || '';
        const finished = rn.finished_at || '';
        const trig = rn.trigger || '';
        const planName = rn.plan_name_snapshot || '';
        const sub = [trig, rn.scheduled_for || '', finished ? ('finished') : ''].filter(Boolean).join(' · ');
        return `
          <div style="display:flex; justify-content:space-between; gap:12px; padding:10px 0; border-bottom:1px dashed rgba(255,255,255,.12); cursor:pointer;" data-action="crawler-open-run" data-run-id="${this.escapeAttr(rn.id)}">
            <div style="min-width:0;">
              <div style="font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${this.escapeHtml(planName)} <span class="crawler-muted">(${this.escapeHtml(status)})</span></div>
              <div class="crawler-muted" style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${this.escapeHtml(started)}${sub ? (' · ' + this.escapeHtml(sub)) : ''}</div>
            </div>
            <div style="text-align:right; white-space:nowrap;">
              <div>jobs:${jobs} · saved:${saved}</div>
              ${failed ? `<span class="crawler-badge fail">failed:${failed}</span>` : `<span class="crawler-badge ok">ok</span>`}
            </div>
          </div>
        `;
      }).join('');
    } catch (e) {
      console.error(e);
      this.toast('刷新运行记录失败：' + ((e && e.message) ? e.message : '请检查后端日志'), 'error');
    }
  },

  async openRun(runId) {
    try {
      this.state.selectedRunId = runId;
      const r = await CrawlerAPI.getRun(runId);
      const data = (r && r.data) ? r.data : r;
      const detailEl = document.getElementById('runDetail');
      const jobsEl = document.getElementById('runJobs');
      if (detailEl) {
        const sum = (data.summary && typeof data.summary === 'object') ? data.summary : {};
        detailEl.innerHTML = `
          <div style="line-height:1.8;">
            <div><b>${this.escapeHtml(data.plan_name_snapshot || '')}</b> <span class="crawler-muted">(${this.escapeHtml(data.status || '')})</span></div>
            <div class="crawler-muted">run_id: ${this.escapeHtml(data.id || '')}</div>
            <div>trigger: ${this.escapeHtml(data.trigger || '')}${data.scheduled_for ? (' · scheduled_for: ' + this.escapeHtml(data.scheduled_for)) : ''}</div>
            <div>started: ${this.escapeHtml(data.started_at || '')}${data.finished_at ? (' · finished: ' + this.escapeHtml(data.finished_at)) : ''}</div>
            <div>jobs_total: ${this.escapeHtml(String(sum.jobs_total ?? ''))} · done: ${this.escapeHtml(String(sum.jobs_done ?? ''))} · failed: ${this.escapeHtml(String(sum.jobs_failed ?? ''))}</div>
            <div>saved: ${this.escapeHtml(String(sum.saved ?? ''))} · errors: ${this.escapeHtml(String(sum.errors ?? ''))}</div>
          </div>
        `;
      }

      if (jobsEl) {
        jobsEl.innerHTML = '<div class="crawler-muted">正在加载任务列表…</div>';
      }
      const jr = await CrawlerAPI.listRunJobs(runId, { limit: '200', offset: '0' });
      const jdata = (jr && jr.data) ? jr.data : jr;
      const jobs = (jdata && jdata.jobs) ? jdata.jobs : [];
      if (!jobsEl) return;
      if (!Array.isArray(jobs) || !jobs.length) {
        jobsEl.innerHTML = '<div class="crawler-muted">暂无任务</div>';
        return;
      }
      const rows = jobs.map(j => {
        const err = j.last_error ? `<div class="crawler-muted" style="max-width:620px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${this.escapeHtml(j.last_error)}</div>` : '';
        return `
          <div style="padding:8px 0; border-bottom:1px dashed rgba(255,255,255,.10);">
            <div style="display:flex; justify-content:space-between; gap:10px;">
              <div style="min-width:0;">
                <div><b>${this.escapeHtml(j.kind || '')}</b> <span class="crawler-muted">${this.escapeHtml(j.source || '')}</span></div>
                <div class="crawler-muted" style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${this.escapeHtml(j.id || '')}</div>
              </div>
              <div style="text-align:right; white-space:nowrap;">
                <div>${this.escapeHtml(j.status || '')}</div>
                <div class="crawler-muted">attempt:${this.escapeHtml(String(j.attempt ?? ''))}</div>
              </div>
            </div>
            ${err}
          </div>
        `;
      }).join('');
      jobsEl.innerHTML = rows;
    } catch (e) {
      console.error(e);
      this.toast('加载记录详情失败', 'error');
    }
  },
  async validateCron() {
    try {
      const cron = this.getVal('cfg_planner_cron') || this.getVal('cfg-cron') || '';
      const r = await CrawlerAPI.validateCron(cron);
      const runs = (r && r.next_runs) ? r.next_runs.join(' | ') : '';
      this.toast(`Cron 合法：下次触发 ${runs}`, 'success');
      this.pushActivity('Cron：校验 OK');
    } catch (e) {
      console.error(e);
      this.toast('Cron 无效：请检查表达式格式', 'error');
      this.pushActivity('Cron：校验失败');
    }
  },
  async cleanup() {
    try {
      const okd = parseInt(this.getVal('cfg_success_keep_days') || '3', 10);
      const fkd = parseInt(this.getVal('cfg_failed_keep_days') || '7', 10);
      this.toast('● 正在清理旧数据…', 'info');
      const r = await CrawlerAPI.cleanup({ success_keep_days: okd, failed_keep_days: fkd });
      this.toast(`清理完成：删除 jobs=${r.jobs_deleted||0} deliveries=${r.deliveries_deleted||0}`, 'success');
      this.pushActivity('高级：清理完成');
      this.debounce('after_cleanup', () => { this.refreshTasks(); }, 600);
    } catch (e) {
      console.error(e);
      this.toast('清理失败：请检查 crawler 数据库权限/连接', 'error');
      this.pushActivity('高级：清理失败');
    }
  },

  /* ===== Utils ===== */
  setVal(id, v) { const el=document.getElementById(id); if (el) el.value = (v === null || v === undefined) ? '' : String(v); },
  getVal(id) { const el=document.getElementById(id); return el ? (el.value || '').trim() : ''; },
  setChecked(id, v) { const el=document.getElementById(id); if (el) el.checked = !!v; },
  getChecked(id) { const el=document.getElementById(id); return !!(el && el.checked); },
  getInt(id) {
    const raw = this.getVal(id);
    if (raw === '') return null;
    const n = parseInt(raw, 10);
    return Number.isFinite(n) ? n : null;
  },

  getFloat(id) {
    const raw = this.getVal(id);
    if (raw === '') return null;
    const n = parseFloat(raw);
    return Number.isFinite(n) ? n : null;
  },

  safeDomId(s) {
    return String(s || '').replace(/[^a-zA-Z0-9_-]/g, '_');
  },

  copyElementText(elId, okMsg='已复制') {
    const el = document.getElementById(elId);
    const txt = el ? (el.textContent || '') : '';
    return this.copyText(txt, okMsg);
  },

  copyText(txt, okMsg='已复制', btnEl=null) {
    const v = (txt || '').trim();
    if (!v) { this.toast('没有可复制内容', 'warn'); return; }

    const flashOk = () => {
      try {
        if (!btnEl) return;
        const prev = btnEl.innerHTML;
        btnEl.innerHTML = '已复制';
        setTimeout(() => { try { btnEl.innerHTML = prev; } catch(e) {} }, 800);
      } catch(e) {}
    };

    // 非安全上下文下（地址栏提示“不安全”）iOS/Safari 对 clipboard API 很挑；
    // 做一个可靠 fallback：textarea + execCommand('copy')
    const tryLegacy = () => {
      try {
        const ta = document.createElement('textarea');
        ta.value = v;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, ta.value.length);
        const ok = document.execCommand('copy');
        document.body.removeChild(ta);
        return ok;
      } catch (e) {
        return false;
      }
    };

    const onOk = () => { flashOk(); this.toast(okMsg, 'success'); };
    const onFail = () => { this.toast('复制失败', 'error'); };

    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(v).then(onOk).catch(() => {
        const ok = tryLegacy();
        if (ok) onOk(); else onFail();
      });
      return;
    }

    const ok = tryLegacy();
    if (ok) onOk(); else onFail();
  },

  // flash button text briefly and restore
  flashBtn(btnEl, tempHtml, ms=800, restoreHtml=null, restoreDisabled=null) {
    try {
      if (!btnEl) return;
      const prev = restoreHtml !== null ? restoreHtml : btnEl.innerHTML;
      const prevDis = restoreDisabled !== null ? restoreDisabled : btnEl.disabled;
      btnEl.innerHTML = tempHtml;
      btnEl.disabled = true;
      setTimeout(() => {
        try {
          btnEl.innerHTML = prev;
          btnEl.disabled = prevDis;
        } catch(e) {}
      }, ms);
    } catch(e) {}
  },

  escapeHtml(s) {
    return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  },
  escapeAttr(s) { return this.escapeHtml(s).replace(/`/g, '&#96;'); }
};

window.CrawlerUI = CrawlerUI;
registerCrawlerActionHandlers();
document.addEventListener('DOMContentLoaded', () => CrawlerUI.init());
