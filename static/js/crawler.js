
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
  async _readJson(res) {
    try { return await res.json(); } catch (e) {
      try { const t = await res.text(); return { _non_json: true, text: t }; } catch (_e) { return null; }
    }
  },
  async _get(url) {
    const res = await fetch(url, { credentials: 'include' });
    const j = await this._readJson(res);
    if (!res.ok) {
      const err = new Error('http_' + res.status);
      err.status = res.status;
      err.payload = j;
      try {
        const msg = (j && (j.message || j.detail || (j.error && (j.error.message || j.error)) || (j.error && j.error.code))) || '';
        if (msg) err.message = msg;
        if (j && j._non_json && j.text) err.message = j.text.slice(0,200);
      } catch(e) {}
      throw err;
    }
    return j;
  },
  async _post(url, body) {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : '{}',
    });
    const j = await this._readJson(res);
    if (!res.ok) {
      const err = new Error('http_' + res.status);
      err.status = res.status;
      err.payload = j;
      try {
        const msg = (j && (j.message || j.detail || (j.error && (j.error.message || j.error)) || (j.error && j.error.code))) || '';
        if (msg) err.message = msg;
        if (j && j._non_json && j.text) err.message = j.text.slice(0,200);
      } catch(e) {}
      throw err;
    }
    return j;
  },
  async _patch(url, body) {
    const res = await fetch(url, {
      method: 'PATCH',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
    const j = await this._readJson(res);
    if (!res.ok) {
      const err = new Error('http_' + res.status);
      err.status = res.status;
      err.payload = j;
      try {
        const msg = (j && (j.message || j.detail || (j.error && (j.error.message || j.error)) || (j.error && j.error.code))) || '';
        if (msg) err.message = msg;
        if (j && j._non_json && j.text) err.message = j.text.slice(0,200);
      } catch(e) {}
      throw err;
    }
    return j;
  },
  async _delete(url) {
    const res = await fetch(url, { method: 'DELETE', credentials: 'include' });
    const j = await this._readJson(res);
    if (!res.ok) {
      const err = new Error('http_' + res.status);
      err.status = res.status;
      err.payload = j;
      try {
        const msg = (j && (j.message || j.detail || (j.error && (j.error.message || j.error)) || (j.error && j.error.code))) || '';
        if (msg) err.message = msg;
        if (j && j._non_json && j.text) err.message = j.text.slice(0,200);
      } catch(e) {}
      throw err;
    }
    return j;
  },

  getStatus() { return this._get('/admin/crawler/status'); },
  getConfig() { return this._get('/admin/crawler/config.json'); },
  saveConfig(patch) { return this._post('/admin/crawler/config.json', patch); },

  // 立即插入一次 planner discover jobs（后端异步抓取/入库）
  runOnce() { return this._post('/admin/crawler/run_once', {}); },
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

  getMeta() { return this._get('/admin/crawler/meta'); },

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
  },

  init() {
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

    this.loadMeta().finally(() => this.refreshAll());
    // default tab: home (content wall)
    this.switchTab('home', { silent: true });

    // ---- bind simple events (safe when elements missing) ----
    const subsSearch = document.getElementById('subsSearch');
    if (subsSearch) subsSearch.addEventListener('input', () => this.debounce('subsSearch', () => this.refreshSubs(), 250));

    const editSources = document.getElementById('editSources');
    if (editSources) editSources.addEventListener('change', () => this.onEditSourcesChange());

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
      this.state.meta = (r && r.ok) ? (r.data || null) : null;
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
    // Backward/forward compatibility: some code expects unwrapped data, others expect {ok,data,meta}
    if (resp && typeof resp === 'object' && Object.prototype.hasOwnProperty.call(resp, 'ok') && Object.prototype.hasOwnProperty.call(resp, 'data')) {
      return resp;
    }
    return { ok: true, data: resp, meta: null, error: null };
  },

  respData(resp) {
    return this.normalizeApiResp(resp).data;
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
  debouncedRefreshLogs() { this.debounce('logs', () => this.refreshLogs(), 250); },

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

  switchTab(tab, opts={}) {
    this.state.tab = tab;

    document.querySelectorAll('.hotlist-tab').forEach(btn => {
      btn.classList.toggle('active', btn.getAttribute('data-tab') === tab);
    });

    const panels = ['home','overview','subs','config'];
    panels.forEach(p => {
      const el = document.getElementById('tab-' + p);
      if (el) el.style.display = (p === tab) ? '' : 'none';
    });

    if (!opts.silent) {
      if (tab === 'home') { this.refreshHome(); this.refreshItems(); }
      if (tab === 'subs') this.refreshSubs();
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
      set('stDeliver', '● 未连接');
      set('stDbDsn', '');
      this.setVal('cfg_db_dsn', '');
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

    const dsn = d?.db?.dsn_masked || d?.db?.dsn || '';
    set('stDbDsn', dsn ? ('DSN: ' + dsn) : '');
    this.setVal('cfg_db_dsn', dsn);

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
      if (!resp || resp.ok === false) throw new Error(this.getErrMsg(resp, 'home_failed'));
      const data = resp.data || {};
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
        hintEl.textContent = '无法加载统计：爬虫未启动/数据库未连接（请先修复依赖 bs4/lxml 或检查 CRAWLER_PG_DSN）。';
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
        <button class="crawler-section-row${active}" onclick="CrawlerUI.openSectionFromHome('${this.escapeAttr(name)}')">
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
    if (st === 'delivered' || st.includes('delivered')) return { cls:'done', text:'已完成' };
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
        : `<div class="crawler-poster-fallback">🎞️</div>`;
      const dt0 = String((defaults && defaults.deliver_to) ? defaults.deliver_to : autoDeliverTo);
      const deliverTo = (dt0 === '115' && !enabled115 && enabledCD2) ? 'cd2' : dt0;
      const deliverBtns = (() => {
        if (enabled115 && enabledCD2) {
          return `
            <button class="crawler-corner-btn" title="投递到 115" onclick="CrawlerUI.cornerDeliver(event,'${idRaw}','115', this)">▶ 115</button>
            <button class="crawler-corner-btn" title="投递到 CD2" onclick="CrawlerUI.cornerDeliver(event,'${idRaw}','cd2', this)">▶ CD2</button>
          `;
        }
        if (deliverTo) {
          const lbl = (deliverTo === '115') ? '▶ 115' : '▶ CD2';
          return `<button class="crawler-corner-btn" title="投递" onclick="CrawlerUI.cornerDeliver(event,'${idRaw}','${this.escapeAttr(deliverTo)}', this)">${lbl}</button>`;
        }
        return `<button class="crawler-corner-btn" title="投递" disabled>▶ 投递</button>`;
      })();
      return `
      <div class="crawler-poster-card" data-itemid="${id}">
        <div class="crawler-poster-cover">
          ${cover}
          <div class="crawler-status-badge ${badge.cls}">${badge.text}</div>

          
          <div class="crawler-corner-actions">
            ${deliverBtns}
            <button class="crawler-corner-btn" title="复制磁力" ${(!idRaw && !magnet)?'disabled':''} onclick="CrawlerUI.cornerCopyMagnet(event,'${idRaw}','${this.escapeAttr(magnet)}', this)">⎘ 复制磁力</button>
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
    // 立即给“点上了”的按钮反馈（和复制磁力一致：0.8s 后恢复）
    this.flashBtn(btnEl, '⏳ 已提交', 800);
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

    this.copyText(m, '已复制磁力', btnEl);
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

      const kvRow = (k, v, isHtml=false) => {
        const kk = this.escapeHtml(k);
        const vv = isHtml ? v : this.escapeHtml(v || '-');
        return `<div>${kk}</div><div>${vv}</div>`;
      };

      const linkHtml = detailUrl
        ? `<a href="${this.escapeAttr(detailUrl)}" target="_blank" rel="noreferrer">打开原帖</a>`
        : '-';

      const actorsHtml = actors.length
        ? actors.map(a => `<span class="crawler-chip" onclick="CrawlerUI.applyQuickSearch('${this.escapeAttr(a)}')">${this.escapeHtml(a)}</span>`).join(' ')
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
          ${kvRow('磁力', magnet ? `<div style="word-break:break-all;">${this.escapeHtml(magnet)}</div>` : '-', true)}
        </div>
        ${previewsHtml}
        ${tasksHtml}
        <div style="display:flex; gap:10px; margin-top:12px;">
          ${this.state?.config?.deliver_115?.enabled ? `<button class="hotlist-btn hotlist-btn-primary" onclick="CrawlerUI.deliverWithBtn(this,'${this.escapeAttr(itemId)}','115')">▶ 投递115</button>` : ``}
          ${this.state?.config?.deliver_cd2?.enabled ? `<button class="hotlist-btn hotlist-btn-secondary" onclick="CrawlerUI.deliverWithBtn(this,'${this.escapeAttr(itemId)}','cd2')">▶ 投递CD2</button>` : ``}
          <button class="hotlist-btn hotlist-btn-secondary" onclick="CrawlerUI.copyText('${this.escapeAttr(magnet)}','已复制磁力')">复制磁力</button>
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

  // Deliver with button feedback (like "复制磁力" flash state)
  async deliverWithBtn(btnEl, itemId, deliverTo) {
    const prev = btnEl ? btnEl.innerHTML : null;
    const prevDisabled = btnEl ? btnEl.disabled : null;
    try {
      if (btnEl) { btnEl.disabled = true; btnEl.innerHTML = '⏳ 提交中'; }
    } catch(e) {}

    try {
      await this.quickDeliver(itemId, deliverTo);
      // 成功：短暂显示“已受理/已投递”再恢复
      this.flashBtn(btnEl, '✅ 已受理', 800, prev, prevDisabled);
    } catch (e) {
      this.flashBtn(btnEl, '❌ 失败', 800, prev, prevDisabled);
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

      if (enabledFilter === 'enabled') {
        filtered = filtered.filter(s => !!(s.is_enabled ?? s.enabled));
      } else if (enabledFilter === 'disabled') {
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
    } catch (e) {
      console.error(e);
      this.toast('加载订阅失败', 'error');
    }
  },

  // 新版订阅页是“表格 + 弹窗编辑”，这里渲染表格 tbody
  renderSubsList(subs) {
    const tbody = document.getElementById('subsTbody');
    if (!tbody) return;
    tbody.innerHTML = '';

    const toText = (arr, max=4) => {
      const a = Array.isArray(arr) ? arr.filter(Boolean) : [];
      if (!a.length) return '-';
      if (a.length <= max) return a.join(' / ');
      return a.slice(0, max).join(' / ') + ` …(+${a.length-max})`;
    };

    subs.forEach(s => {
      const rule = s.rule || {};
      const sources = Array.isArray(rule.sources) ? rule.sources : (rule.source ? [rule.source] : []);
      const secBy = (rule.sections_by_source && typeof rule.sections_by_source === 'object') ? rule.sections_by_source : {};
      const sectionsFlat = [];
      Object.keys(secBy || {}).forEach(src => {
        const secs = Array.isArray(secBy[src]) ? secBy[src] : [];
        secs.forEach(x => sectionsFlat.push(`${src}:${x}`));
      });

      const keywords = Array.isArray(rule.keywords) ? rule.keywords : [];
      const mode = rule.mode || 'auto';

      const targets = Array.isArray(s.deliver_targets) && s.deliver_targets.length
        ? s.deliver_targets
        : (s.deliver_to ? [s.deliver_to] : []);
      const paths = (s.save_paths && typeof s.save_paths === 'object') ? s.save_paths : {};
      const p115 = paths['115'] || (s.deliver_to === '115' ? (s.save_path || '') : '') || '';
      const pcd2 = paths['cd2'] || (s.deliver_to === 'cd2' ? (s.save_path || '') : '') || '';

      const enabled = !!(s.is_enabled ?? s.enabled);
      const notify = (s.notify_enabled !== false);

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
            <span class="crawler-badge">${this.escapeHtml(mode)}</span>
          </div>
        </td>
        <td class="col-act">
          <div style="display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;">
            <button class="hotlist-btn hotlist-btn-secondary" onclick="CrawlerUI.openSubModal('${this.escapeAttr(String(s.id||''))}')">编辑</button>
            <button class="hotlist-btn hotlist-btn-secondary" onclick="CrawlerUI.toggleSub('${this.escapeAttr(String(s.id||''))}', ${enabled ? 'false' : 'true'})">${enabled ? '停用' : '启用'}</button>
            <button class="hotlist-btn hotlist-btn-danger" onclick="CrawlerUI.deleteSub('${this.escapeAttr(String(s.id||''))}')">删除</button>
          </div>
        </td>
      `;
      tbody.appendChild(tr);
    });
  },
  renderSubsList(subs) {
    const box = document.getElementById('subsList');
    if (!box) return;
    box.innerHTML = '';
    subs.forEach(s => {
      const rule = s.rule || {};
      const sources = Array.isArray(rule.sources) ? rule.sources : (rule.source ? [rule.source] : []);
      const secBy = rule.sections_by_source || (rule.section ? {[sources[0] || 'sehuatang']: [rule.section]} : {});
      const secCount = Object.values(secBy || {}).reduce((a, arr) => a + (Array.isArray(arr) ? arr.length : 0), 0);
      const mode = rule.mode || 'auto';
      const kws = Array.isArray(rule.keywords) ? rule.keywords : [];
      const title = (s.name && String(s.name).trim())
        ? String(s.name).trim()
        : (kws.length ? kws.slice(0, 3).join(' / ') : `订阅 #${String(s.id||'').slice(0,6)}`);
      const subline = `${sources.length || 0}源 / ${secCount || 0}板块  ·  ${mode}  ·  ${(s.deliver_to||'115')}:${(s.save_path||'')}`;
      const active = String(this.state.selectedSubId||'') === String(s.id||'');
      const el = document.createElement('div');
      el.className = 'crawler-sub-item' + (active ? ' active' : '');
      el.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
          <div>
            <div style="font-weight:700;">${this.escapeHtml(title)}</div>
            <div style="opacity:.8;font-size:12px;margin-top:4px;">${this.escapeHtml(subline)}</div>
          </div>
          <div>
            ${(s.is_enabled ?? s.enabled) ? '<span class="crawler-badge ok">启用</span>' : '<span class="crawler-badge">停用</span>'}
          </div>
        </div>
      `;
      el.addEventListener('click', () => this.selectSub(s.id));
      box.appendChild(el);
    });
  },

  selectSub(subId) {
    this.state.selectedSubId = subId;
    const subs = this.state.subs || [];
    const s = subs.find(x => String(x.id) === String(subId));
    if (!s) return;
    // rerender list to update active class
    this.renderSubsList((this.state.subs || []).filter(x => {
      const q = (document.getElementById('subsSearch')?.value || '').trim().toLowerCase();
      if (!q) return true;
      const rule = x.rule || {};
      const blob = `${x.id||''} ${x.name||''} ${(rule.sources||[]).join(' ')} ${JSON.stringify(rule.sections_by_source||{})} ${(rule.keywords||[]).join(' ')}`.toLowerCase();
      return blob.includes(q);
    }));
    this.fillEditForm(s);
  },

  fillEditForm(s) {
    const titleEl = document.getElementById('editTitle');
    if (titleEl) {
      const rule = s.rule || {};
      const kws = Array.isArray(rule.keywords) ? rule.keywords : [];
      titleEl.textContent = (s.name && String(s.name).trim())
        ? String(s.name).trim()
        : (kws.length ? kws.slice(0, 3).join(' / ') : `订阅 #${String(s.id||'').slice(0,6)}`);
    }
    const rule = s.rule || {};
    const sources = Array.isArray(rule.sources) ? rule.sources : (rule.source ? [rule.source] : ['sehuatang']);
    const meta = this.state.meta || {};
    const srcMeta = meta.sources || [];
    const srcSel = document.getElementById('editSources');
    if (srcSel) {
      srcSel.innerHTML = srcMeta.map(x => `<option value="${this.escapeAttr(x.id)}">${this.escapeHtml(x.label||x.id)} (${this.escapeHtml(x.id)})</option>`).join('');
      Array.from(srcSel.options || []).forEach(op => { op.selected = sources.includes(op.value); });
    }
    const modeSel = document.getElementById('editMode');
    if (modeSel) {
      const modes = meta.modes || [];
      modeSel.innerHTML = modes.map(m => `<option value="${this.escapeAttr(m.id)}">${this.escapeHtml(m.label||m.id)}</option>`).join('');
      modeSel.value = rule.mode || 'auto';
    }
    // build sections list for selected sources
    this.onEditSourcesChange();
    const secSel = document.getElementById('editSections');
    const secBy = rule.sections_by_source || {};
    const want = new Set();
    Object.keys(secBy).forEach(src => {
      (secBy[src] || []).forEach(sec => want.add(`${src}::${sec}`));
    });
    if (secSel) {
      Array.from(secSel.options || []).forEach(op => { op.selected = want.has(op.value); });
    }
    this.setVal('editKeywords', (rule.keywords || []).join(', '));
    this.setVal('editSavePath', s.save_path || '');
    this.setVal('editDeliverTo', s.deliver_to || '115');
    this.setChecked('editEnabled', !!s.enabled);
  },

  onEditSourcesChange() {
    const meta = this.state.meta || {};
    const sectionsBySource = meta.sections_by_source || {};
    const srcSel = document.getElementById('editSources');
    const secSel = document.getElementById('editSections');
    if (!srcSel || !secSel) return;
    const picked = Array.from(srcSel.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    const sources = picked.length ? picked : [meta?.defaults?.source || 'sehuatang'];
    const prev = new Set(Array.from(secSel.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean));
    const opts = [];
    sources.forEach(src => {
      const secs = (sectionsBySource[src] && sectionsBySource[src].length) ? sectionsBySource[src] : CRAWLER_DEFAULT_SECTIONS;
      secs.forEach(sec => {
        opts.push({ val: `${src}::${sec}`, label: `${src} / ${sec}`, src });
      });
    });
    secSel.innerHTML = opts.map(o => `<option value="${this.escapeAttr(o.val)}">${this.escapeHtml(o.label)}</option>`).join('');
    let restored = 0;
    Array.from(secSel.options || []).forEach(op => {
      if (prev.has(op.value)) { op.selected = true; restored += 1; }
    });
    if (restored === 0) {
      const firstBySrc = {};
      opts.forEach(o => { if (!(o.src in firstBySrc)) firstBySrc[o.src] = o.val; });
      Array.from(secSel.options || []).forEach(op => {
        const src = (String(op.value||'').split('::')[0]||'').trim();
        if (src && firstBySrc[src] === op.value) op.selected = true;
      });
    }
  },

  _collectEditRule() {
    const srcSel = document.getElementById('editSources');
    const secSel = document.getElementById('editSections');
    const sources = Array.from(srcSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    const secVals = Array.from(secSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    const bySrc = {};
    secVals.forEach(v => {
      const parts = v.split('::');
      const src = (parts[0] || '').trim();
      const sec = (parts.slice(1).join('::') || '').trim();
      if (!src || !sec) return;
      bySrc[src] = bySrc[src] || [];
      if (!bySrc[src].includes(sec)) bySrc[src].push(sec);
    });
    const kwRaw = (this.getVal('editKeywords') || '').split(',').map(s => s.trim()).filter(Boolean);
    const mode = this.getVal('editMode') || 'auto';
    return { sources: sources.length ? sources : ['sehuatang'], sections_by_source: bySrc, keywords: kwRaw, mode };
  },

  async saveSubEdit() {
    const id = this.state.selectedSubId;
    if (!id) { this.toast('请先选择一条订阅', 'info'); return; }
    try {
      const rule = this._collectEditRule();
      await CrawlerAPI.updateSubscription(id, {
        is_enabled: this.getChecked('editEnabled'),
        deliver_to: this.getVal('editDeliverTo') || '115',
        save_path: this.getVal('editSavePath') || '',
        sources: rule.sources,
        sections_by_source: rule.sections_by_source,
        keywords: rule.keywords,
        mode: rule.mode,
      });
      this.toast('已保存', 'success');
      this.pushActivity(`订阅：保存 ${id}`);
      await this.refreshSubs();
    } catch (e) {
      console.error(e);
      this.toast('保存失败', 'error');
    }
  },

  async toggleSelectedSub() {
    const id = this.state.selectedSubId;
    if (!id) { this.toast('请先选择一条订阅', 'info'); return; }
    const enabled = !this.getChecked('editEnabled');
    await this.toggleSub(id, enabled);
    this.setChecked('editEnabled', enabled);
  },

  async deleteSelectedSub() {
    const id = this.state.selectedSubId;
    if (!id) { this.toast('请先选择一条订阅', 'info'); return; }
    await this.deleteSub(id);
    this.state.selectedSubId = null;
    const title = document.getElementById('editTitle');
    if (title) title.textContent = '选择一条订阅';
  },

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
      { id: 'javbus', label: 'JavBus' },
      { id: 'javbee', label: 'JavBee' },
      { id: 't66y', label: 'T66Y' },
    ];
    const srcEl = document.getElementById('subSource');
    if (srcEl) {
      srcEl.innerHTML = sources.map(s => `<option value="${this.escapeAttr(s.id)}">${this.escapeHtml(s.label || s.id)}（${this.escapeHtml(s.id)}）</option>`).join('');
    }

    // 2) modes
    const modes = meta.modes || [
      { id: 'auto', label: '自动（推荐）' },
      { id: 'fast', label: '快速（HTTP）' },
      { id: 'compat', label: '防拦截（FS）' },
      { id: 'browser', label: '浏览器（最稳）' },
    ];
    const modeEl = document.getElementById('subMode');
    if (modeEl) {
      modeEl.innerHTML = modes.map(m => `<option value="${this.escapeAttr(m.id)}">${this.escapeHtml(m.label || m.id)}</option>`).join('');
    }

    // 3) sections candidates (datalist)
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
      document.getElementById('subMode').value = (this.state.meta?.defaults?.mode) || 'auto';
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

      document.getElementById('subMode').value = rule.mode || 'auto';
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
    const srcSelect = document.getElementById(kind.includes('source') ? (kind.startsWith('cron') ? 'cfg_cron_source' : 'subSource') : (kind.startsWith('cron') ? 'cfg_cron_source' : 'subSource'));

    // helpers
    const readSelected = (selectEl) => new Set(Array.from(selectEl?.selectedOptions || []).map(o => (o.value||'').trim()).filter(Boolean));

    if (kind === 'cron_source') {
      title.textContent = '选择抓取来源（可多选）';
      const opts = (Array.isArray(meta.sources) ? meta.sources : []).map(s => {
        const id = (typeof s === 'string') ? s : (s.id || '');
        const label = (typeof s === 'string') ? s : (s.label || s.id || '');
        const txt = (label && label !== id) ? `${label} (${id})` : id;
        return { value: id, label: txt };
      }).filter(o => o.value);
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(document.getElementById('cfg_cron_source'));
    } else if (kind === 'sub_source') {
      title.textContent = '选择来源（可多选）';
      const opts = (Array.isArray(meta.sources) ? meta.sources : []).map(s => {
        const id = (typeof s === 'string') ? s : (s.id || '');
        const label = (typeof s === 'string') ? s : (s.label || s.id || '');
        const txt = (label && label !== id) ? `${label} (${id})` : id;
        return { value: id, label: txt };
      }).filter(o => o.value);
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(document.getElementById('subSource'));
    } else if (kind === 'cron_section') {
      title.textContent = '选择抓取板块（可多选）';
      const sel = document.getElementById('cfg_cron_section');
      const opts = Array.from(sel?.options || []).map(o => ({ value: o.value, label: o.textContent || o.value }));
      this.pickerState.options = opts;
      this.pickerState.selected = readSelected(sel);
    } else if (kind === 'sub_section') {
      title.textContent = '选择板块（可多选）';
      const sel = document.getElementById('subSection');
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

    if (kind === 'cron_source') {
      applyToSelect('cfg_cron_source');
      this.onCronSourceChange();
      this._updatePickerTextFromSelect('cfg_cron_source', 'cronSourceText', 3);
      this._updatePickerTextFromSelect('cfg_cron_section', 'cronSectionText', 2);
    } else if (kind === 'sub_source') {
      applyToSelect('subSource');
      this.onSubSourceChange();
      this._updatePickerTextFromSelect('subSource', 'subSourceText', 3);
      this._updatePickerTextFromSelect('subSection', 'subSectionText', 2);
    } else if (kind === 'cron_section') {
      applyToSelect('cfg_cron_section');
      this._updatePickerTextFromSelect('cfg_cron_section', 'cronSectionText', 2);
    } else if (kind === 'sub_section') {
      applyToSelect('subSection');
      this._updatePickerTextFromSelect('subSection', 'subSectionText', 2);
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

  async saveSubscription() {
    const id = (document.getElementById('subId').value || '').trim();

    const srcSel = document.getElementById('subSource');
    const secSel = document.getElementById('subSection');
    const mode = (document.getElementById('subMode').value || 'auto').trim();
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
    const payload = { name, sources, sections_by_source, mode, keywords, deliver_targets, save_paths, deliver_to, save_path, notify_enabled, is_enabled: enabled };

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
  async refreshTasks() {
    const deliver_to = document.getElementById('taskFilterDeliverTo')?.value || '';
    const status = document.getElementById('taskFilterStatus')?.value || '';

    const params = {};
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
      if (countEl) countEl.textContent = `共 ${tasks.length} 条`;
      document.getElementById('tasksEmpty').style.display = tasks.length ? 'none' : '';
    } catch (e) {
      console.warn('refreshTasks failed', e);
      if (document.getElementById('tasksTbody')) this.toast('加载任务失败', 'error');
    }
  },

  renderTasksTable(tasks) {
    const tb = document.getElementById('tasksTbody');
    if (!tb) return;

    tb.innerHTML = tasks.map(t => {
      const updated = this.escapeHtml(t.updated_at || t.created_at || '-');
      const title = this.escapeHtml(t.title || t.item_title || t.item_id || '-');
      const deliver = this.escapeHtml(t.deliver_to || '-');
      const path = this.escapeHtml(t.save_path || '-');
      const statusRaw = (t.status || '').toString();
      const remoteStatusRaw = (t.remote_status || '').toString();
      const status = this.escapeHtml(statusRaw || '-');
      const remoteStatus = this.escapeHtml(remoteStatusRaw || '-');
      const retry = this.escapeHtml(String(t.retry_count ?? 0));
      const errFull = (t.last_error || t.remote_error_msg || t.remote_error_code || t.error || '').toString();
      const err = this.escapeHtml(errFull.slice(0, 120));

      const cd2id = this.escapeHtml(t.remote_task_id || '');
      const prog = (t.remote_progress ?? '');
      const progText = (prog === '' || prog === null || prog === undefined) ? '' : `${this.escapeHtml(String(prog))}%`;

      let badge = status;
      if (statusRaw === 'submitted') badge = '📨已受理';
      if (statusRaw === 'success') badge = '✅成功';
      if (statusRaw === 'failed') badge = '❌失败';
      if (statusRaw === 'pending') badge = '⏳排队中';
      if (statusRaw === 'running') badge = '🚀提交中';

      const id = this.escapeAttr(t.task_id || t.id || '');

      return `
        <tr>
          <td>${updated}</td>
          <td>${title}</td>
          <td>${deliver}</td>
          <td>${path}</td>
          <td>${badge}<div class="muted" style="font-size:12px;">${remoteStatus}${progText ? ' · ' + progText : ''}</div></td>
          <td>${retry}</td>
          <td title="${this.escapeAttr(errFull)}">${err}</td>
          <td style="white-space:nowrap;">
            ${cd2id ? `<button class="hotlist-btn hotlist-btn-secondary" onclick="CrawlerUI.copyText('${this.escapeAttr(t.remote_task_id)}')">复制CD2ID</button>` : ''}
            <button class="hotlist-btn hotlist-btn-secondary" onclick="CrawlerUI.retryTask('${id}')">重试</button>
          </td>
        </tr>
      `;
    }).join('');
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

  /* ===== Logs ===== */
  async refreshLogs() {
    const level = document.getElementById('logLevel')?.value || '';
    const q = document.getElementById('logSearch')?.value || '';
    const params = {};
    if (level) params.level = level;
    if (q) params.q = q;

    try {
      const data = await CrawlerAPI.getLogs(params);
      const lines = (data.lines || []).join('\n');
      const box = document.getElementById('logBox');
      if (box) box.textContent = lines || '暂无日志';
      if (document.getElementById('logAutoScroll')?.checked && box) box.scrollTop = box.scrollHeight;
    } catch (e) {
      this.toast('加载日志失败', 'error');
    }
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

      this.pushActivity('配置：已加载');
      return cfg;
    } catch (e) {
      this.toast('加载配置失败', 'error');
    }
  },

  fillConfigForm(cfg) {
    // 总览里的「抓取配置」仍使用 config.json 的 planner + sources/sections/mode
    this.setChecked('cfg_cron_enabled', !!cfg?.planner?.enabled);
    this.setVal('cfg_planner_cron', cfg?.planner?.cron ?? '');
    this.populateCronSelectors(cfg);

    // 配置页：只保留投递相关（不显示并发/crawler_enabled/定时/超时重试）
    this.setVal('cfg_flaresolverr_url', cfg?.crawler?.flaresolverr_url ?? '');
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

  // -------- Cron target selectors (source/section/mode) --------
  populateCronSelectors(cfg) {
    // meta must be loaded first
    const meta = this.state.meta || {};
    const sourcesMeta = meta?.sources || [];
    const modes = meta?.modes || [];
    const sectionsBySource = meta?.sections_by_source || {};

    const elSrc = document.getElementById('cfg_cron_source');
    const elSec = document.getElementById('cfg_cron_section');
    const elMode = document.getElementById('cfg_cron_mode');
    if (!elSrc || !elSec || !elMode) return;

    // build source options
    elSrc.innerHTML = '';
    sourcesMeta.forEach(s => {
      const opt = document.createElement('option');
      opt.value = s.id;
      opt.textContent = `${s.label} (${s.id})`;
      elSrc.appendChild(opt);
    });

    // build mode options
    elMode.innerHTML = '';
    modes.forEach(m => {
      const opt = document.createElement('option');
      opt.value = m.id;
      opt.textContent = m.label;
      elMode.appendChild(opt);
    });

    // current values from config (fallback to meta defaults)
    const curSources = (cfg?.crawler?.sources && cfg.crawler.sources.length)
      ? cfg.crawler.sources
      : [meta?.defaults?.source || 'sehuatang'];

    Array.from(elSrc.options || []).forEach(op => { op.selected = curSources.includes(op.value); });

    const curMode = (cfg?.sehuatang?.default_mode) ? cfg.sehuatang.default_mode : (meta?.defaults?.mode || 'auto');
    elMode.value = curMode;

    // fill sections based on selected sources
    this.onCronSourceChange();

    // preselect sections from config
    const wanted = new Set();
    (cfg?.sehuatang?.sections || []).forEach(sec => wanted.add(`sehuatang::${sec}`));
    (cfg?.t66y?.sections || []).forEach(sec => wanted.add(`t66y::${sec}`));
    (cfg?.javbus?.categories || []).forEach(sec => wanted.add(`javbus::${sec}`));

    let restored = 0;
    Array.from(elSec.options || []).forEach(op => {
      if (wanted.has(op.value)) {
        op.selected = true;
        restored += 1;
      }
    });

    if (restored === 0) {
      // auto pick first section for each selected source
      const picked = Array.from(elSrc.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
      const options = Array.from(elSec.options || []);
      const firstBySrc = {};
      options.forEach(op => {
        const src = (String(op.value || '').split('::')[0] || '').trim();
        if (src && !(src in firstBySrc)) firstBySrc[src] = op.value;
      });
      options.forEach(op => {
        const src = (String(op.value || '').split('::')[0] || '').trim();
        if (src && picked.includes(src) && firstBySrc[src] === op.value) op.selected = true;
      });
    }

    // update fake picker text
    this._updatePickerTextFromSelect('cfg_cron_source', 'cronSourceText', 3);
    this._updatePickerTextFromSelect('cfg_cron_section', 'cronSectionText', 2);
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

  onCronSourceChange() {
    const meta = this.state.meta || {};
    const sectionsBySource = meta?.sections_by_source || {};
    const elSrc = document.getElementById('cfg_cron_source');
    const elSec = document.getElementById('cfg_cron_section');
    if (!elSrc || !elSec) return;

    const picked = Array.from(elSrc.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
    const sources = picked.length ? picked : [meta?.defaults?.source || 'sehuatang'];

    // preserve previous selections
    const prev = new Set(Array.from(elSec.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean));

    const opts = [];
    sources.forEach(src => {
      const secs = (sectionsBySource[src] && sectionsBySource[src].length)
        ? sectionsBySource[src]
        : CRAWLER_DEFAULT_SECTIONS;
      secs.forEach(sec => {
        const val = `${src}::${sec}`;
        const label = `${src} / ${sec}`;
        opts.push({val, label, src});
      });
    });

    elSec.innerHTML = opts.map(o => `<option value="${this.escapeAttr(o.val)}">${this.escapeHtml(o.label)}</option>`).join('');

    let restored = 0;
    Array.from(elSec.options || []).forEach(op => {
      if (prev.has(op.value)) {
        op.selected = true;
        restored += 1;
      }
    });

    if (restored === 0) {
      const firstBySrc = {};
      opts.forEach(o => { if (!(o.src in firstBySrc)) firstBySrc[o.src] = o.val; });
      Array.from(elSec.options || []).forEach(op => {
        const src = (String(op.value || '').split('::')[0] || '').trim();
        if (src && firstBySrc[src] === op.value) op.selected = true;
      });
    }

    this._updatePickerTextFromSelect('cfg_cron_source', 'cronSourceText', 3);
    this._updatePickerTextFromSelect('cfg_cron_section', 'cronSectionText', 2);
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
    if (section === 'cron') {
      const srcSel = document.getElementById('cfg_cron_source');
      const secSel = document.getElementById('cfg_cron_section');
      const sources = Array.from(srcSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
      const mode = this.getVal('cfg_cron_mode') || 'auto';

      const secVals = Array.from(secSel?.selectedOptions || []).map(o => (o.value || '').trim()).filter(Boolean);
      const bySrc = {};
      secVals.forEach(v => {
        const parts = v.split('::');
        const src = (parts[0] || '').trim();
        const sec = (parts.slice(1).join('::') || '').trim();
        if (!src || !sec) return;
        if (!bySrc[src]) bySrc[src] = [];
        if (!bySrc[src].includes(sec)) bySrc[src].push(sec);
      });

      const patch = {
        planner: {
          enabled: this.getChecked('cfg_cron_enabled'),
          cron: this.getVal('cfg_planner_cron'),
        },
        crawler: { sources: sources.length ? sources : ['sehuatang'] },
      };

      // Store per-source selections into existing override keys
      if (patch.crawler.sources.includes('sehuatang')) {
        patch.sehuatang = { sections: (bySrc.sehuatang || []), default_mode: mode };
      }
      if (patch.crawler.sources.includes('t66y')) {
        patch.t66y = { sections: (bySrc.t66y || []) };
      }
      if (patch.crawler.sources.includes('javbus')) {
        patch.javbus = { categories: (bySrc.javbus || ['latest']) };
      }
      if (patch.crawler.sources.includes('javbee')) {
        // date-based; keep categories placeholder
        patch.javbus = patch.javbus || { categories: ['latest'] };
      }

      return patch;
    }

    // 新版：配置页只保留投递相关
    if (section === 'deliver') {
      const save115 = this.getVal('cfg_115_save_path') || '';
      const saveCD2 = this.getVal('cfg_cd2_save_path') || '';
      return {
        crawler: {
          // FlareSolverr 可选：留空则不启用
          flaresolverr_url: (this.getVal('cfg_flaresolverr_url') || '').trim(),
        },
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
      this.pushActivity('配置：保存 ' + section);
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
      this.toast(r && r.message ? r.message : '✅ 115 检测通过', 'success');
      this.pushActivity('测试：115 OK');
    } catch (e) {
      console.error(e);
      this.toast('❌ 115 检测失败：请检查 CLOUD115_COOKIE 是否可用', 'error');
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

this.toast('● 正在探测 CD2 接口可达性…', 'info');
      const r = await CrawlerAPI.testCD2(payload);
      const msg = (r && r.message) ? r.message : '✅ CD2 接口可达';
      this.toast(msg, 'success');
      this.pushActivity('测试：CD2 可达');
    } catch (e) {
      console.error(e);
      this.toast('❌ CD2 不可达：请检查 URL/反代/防火墙/API Key', 'error');
      this.pushActivity('测试：CD2 失败');
    }
  },
  async runOnce() {
    try {
      const r = await CrawlerAPI.runOnce();
      const n = (r && typeof r === 'object' && 'attempted' in r) ? r.attempted : null;
      this.toast(`✅ 已触发：立即跑一次${n !== null ? `（已入队 ${n} 个发现任务）` : ''}`,'success');
      this.pushActivity('Cron：立即跑一次');
      // refresh status/items shortly
      this.debounce('after_run_once', () => { this.refreshStatus(); this.refreshItems(); }, 800);
    } catch (e) {
      console.error(e);
      this.toast('❌ 触发失败：crawler 可能未启动或 PG 未就绪', 'error');
      this.pushActivity('Cron：立即跑一次失败');
    }
  },
  async validateCron() {
    try {
      const cron = this.getVal('cfg_planner_cron') || this.getVal('cfg-cron') || '';
      const r = await CrawlerAPI.validateCron(cron);
      const runs = (r && r.next_runs) ? r.next_runs.join(' | ') : '';
      this.toast(`✅ Cron 合法：下次触发 ${runs}`, 'success');
      this.pushActivity('Cron：校验 OK');
    } catch (e) {
      console.error(e);
      this.toast('❌ Cron 无效：请检查表达式格式', 'error');
      this.pushActivity('Cron：校验失败');
    }
  },
  async cleanup() {
    try {
      const okd = parseInt(this.getVal('cfg_success_keep_days') || '3', 10);
      const fkd = parseInt(this.getVal('cfg_failed_keep_days') || '7', 10);
      this.toast('● 正在清理旧数据…', 'info');
      const r = await CrawlerAPI.cleanup({ success_keep_days: okd, failed_keep_days: fkd });
      this.toast(`✅ 清理完成：删除 jobs=${r.jobs_deleted||0} deliveries=${r.deliveries_deleted||0}`, 'success');
      this.pushActivity('高级：清理完成');
      this.debounce('after_cleanup', () => { this.refreshTasks(); }, 600);
    } catch (e) {
      console.error(e);
      this.toast('❌ 清理失败：请检查 crawler 数据库权限/连接', 'error');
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

  copyText(txt, okMsg='已复制', btnEl=null) {
    const v = (txt || '').trim();
    if (!v) { this.toast('没有可复制内容', 'warn'); return; }

    const flashOk = () => {
      try {
        if (!btnEl) return;
        const prev = btnEl.innerHTML;
        btnEl.innerHTML = '✅';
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
document.addEventListener('DOMContentLoaded', () => CrawlerUI.init());
