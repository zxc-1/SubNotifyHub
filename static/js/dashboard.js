document.addEventListener('click', (e)=>{ const btn=document.getElementById('userBtn'); const dd=document.getElementById('userDropdown'); if(!btn||!dd) return; const inside = btn.contains(e.target) || dd.contains(e.target); if(btn.contains(e.target)){ dd.style.display = (dd.style.display==='none' || dd.style.display==='') ? 'block' : 'none'; return; } if(!inside){ dd.style.display='none'; } });

// 导航切换（仅处理有 data-page 的链接）
document.querySelectorAll('.nav a[data-page]').forEach(link => {
    link.addEventListener('click', (e) => {
        e.preventDefault();
        const page = link.dataset.page;
        switchPage(page);
        if (window.innerWidth <= 768 && typeof closeMobileNav === 'function') {
            closeMobileNav();
        }
    });
});

function switchPage(pageName) {
    // 更新导航状态
    document.querySelectorAll('.nav a[data-page]').forEach(a => {
        a.classList.toggle('active', a.dataset.page === pageName);
    });
    
    // 切换页面内容
    document.querySelectorAll('.page-content').forEach(p => {
        p.style.display = 'none';
    });
    
    const targetPage = document.getElementById('page-' + pageName);
    if (targetPage) {
        targetPage.style.display = 'block';
        
        // 加载热榜数据
        if (pageName === 'hotlist' && typeof loadData === 'function') {
            if (!window.hotlistLoaded) {
                loadData();
                window.hotlistLoaded = true;
            }
        }
    }
}

// 数字动画
function animateValue(el, start, end, duration) {
    const range = end - start;
    const startTime = performance.now();
    
    function update(currentTime) {
        const elapsed = currentTime - startTime;
        const progress = Math.min(elapsed / duration, 1);
        const easeOut = 1 - Math.pow(1 - progress, 3);
        const current = Math.floor(start + range * easeOut);
        el.textContent = current.toLocaleString();
        if (progress < 1) requestAnimationFrame(update);
    }
    requestAnimationFrame(update);
}

// ========== 动态数据加载 ==========

/**
 * 加载并渲染统计数据
 */
async function loadDashboardStats() {
    try {
        const result = await DashboardLoader.loadStats();
        if (result.data && result.data.success) {
            renderStats(result.data.data);
        }
    } catch (err) {
        console.warn('加载统计数据失败:', err);
    }
}

/**
 * 渲染统计数据到 hero-stats 区域
 */
function renderStats(stats) {
    const statEls = document.querySelectorAll('.hero-stat');
    if (statEls.length >= 3) {
        // 媒体总数
        const mediaEl = statEls[0].querySelector('.hero-stat-value');
        if (mediaEl && stats.media_total !== undefined) {
            animateValue(mediaEl, 0, stats.media_total, 1500);
        }
        
        // 本周入库
        const weeklyEl = statEls[1].querySelector('.hero-stat-value');
        if (weeklyEl && stats.weekly_additions !== undefined) {
            const suffix = weeklyEl.innerHTML.includes('<span>') ? '<span>+</span>' : '';
            animateValue(weeklyEl, 0, stats.weekly_additions, 1500);
            if (suffix) {
                setTimeout(() => {
                    weeklyEl.innerHTML = stats.weekly_additions.toLocaleString() + suffix;
                }, 1600);
            }
        }
        
        // 热榜订阅
        const hotlistEl = statEls[2].querySelector('.hero-stat-value');
        if (hotlistEl && stats.hotlist_count !== undefined) {
            animateValue(hotlistEl, 0, stats.hotlist_count, 1500);
        }
    }
}

/**
 * 加载并渲染服务状态
 */
async function loadServiceStatus() {
    try {
        const result = await DashboardLoader.loadServices();
        if (result.data && result.data.success) {
            renderServiceStatus(result.data.data);
        }
    } catch (err) {
        console.warn('加载服务状态失败:', err);
    }
}

/**
 * 渲染服务状态
 */
function renderServiceStatus(services) {
    const servicePosters = document.querySelectorAll('.service-poster');
    
    // 服务名称映射
    const serviceMap = {
        'Emby': services.emby,
        'TG Bot': services.telegram,
        '115云盘': services.cloud115,
        'MediaHelp': services.mediahelp
    };
    
    servicePosters.forEach(poster => {
        const nameEl = poster.querySelector('.service-poster-name');
        const statusEl = poster.querySelector('.service-poster-status');
        if (!nameEl || !statusEl) return;
        
        const serviceName = nameEl.textContent.trim();
        const serviceData = serviceMap[serviceName];
        
        if (serviceData) {
            // 更新状态类
            poster.classList.remove('online', 'offline', 'warning');
            if (serviceData.status === 'online') {
                poster.classList.add('online');
            } else if (serviceData.status === 'offline') {
                poster.classList.add('offline');
            } else {
                poster.classList.add('warning');
            }
            
            // 更新状态文本
            if (serviceName === 'TG Bot' && serviceData.mode) {
                statusEl.textContent = serviceData.mode.charAt(0).toUpperCase() + serviceData.mode.slice(1);
            } else {
                statusEl.textContent = serviceData.detail || (serviceData.status === 'online' ? '在线' : '离线');
            }

            // 更新悬浮详情（title）
            try {
                const parts = [];
                if (serviceData.detail) parts.push(serviceData.detail);
                if (serviceData.latency_ms) parts.push(`${serviceData.latency_ms}ms`);
                if (serviceData.checked_at) parts.push(`checked_at=${serviceData.checked_at}`);
                if (serviceData.error) parts.push(`error=${serviceData.error}`);
                if (serviceData.fail_count) parts.push(`fail_count=${serviceData.fail_count}`);
                if (parts.length > 0) poster.title = parts.join(' · ');
            } catch (e) {}
        }
    });
}

/**
 * 绑定“服务状态刷新”按钮
 */
function setupServiceRefreshButton() {
    const btn = document.getElementById('btnRefreshServices');
    if (!btn || typeof DashboardAPI === 'undefined') return;

    btn.addEventListener('click', async () => {
        try {
            btn.disabled = true;
            btn.classList.add('spin');

            // 触发后端立即 healthcheck，然后刷新 UI
            const res = await DashboardAPI.refreshServices();
            if (res && res.success && res.data) {
                // 更新本地缓存，避免下一次被旧缓存覆盖
                if (typeof DashboardCache !== 'undefined') {
                    try { DashboardCache.set('services', res); } catch (e) {}
                }
                renderServiceStatus(res.data);
                if (typeof showToast === 'function') {
                    showToast('服务状态已刷新', 'success');
                }
            } else {
                if (typeof showToast === 'function') {
                    showToast('刷新失败', 'error');
                }
            }
        } catch (err) {
            console.warn('刷新服务状态失败:', err);
            if (typeof showToast === 'function') {
                showToast('刷新失败', 'error');
            }
        } finally {
            btn.classList.remove('spin');
            btn.disabled = false;
        }
    });
}

/**
 * 加载并渲染热榜预览
 */
async function loadHotlistPreview() {
    try {
        const result = await DashboardLoader.loadHotlist(3);
        if (result.data && result.data.success) {
            renderHotlistPreview(result.data.data.subscriptions);
        }
    } catch (err) {
        console.warn('加载热榜预览失败:', err);
    }
}

/**
 * 渲染热榜预览
 */
function renderHotlistPreview(subscriptions) {
    const hotlistMini = document.querySelector('.hotlist-mini');
    if (!hotlistMini) return;
    
    if (!subscriptions || subscriptions.length === 0) {
        hotlistMini.innerHTML = '<div class="hot-row empty">暂无订阅</div>';
        return;
    }
    
    hotlistMini.innerHTML = subscriptions.map((sub, index) => `
        <div class="hot-row">
            <span class="hot-num">${index + 1}</span>
            <span>${sub.list_name || sub.list_key}</span>
            <span class="hot-cnt">${sub.item_count}部</span>
        </div>
    `).join('');
}

/**
 * 加载并渲染图表数据
 */
async function loadChartData(range = 'week') {
    try {
        const result = await DashboardLoader.loadChart(range);
        if (result.data && result.data.success) {
            updateChartData(result.data.data);
        }
    } catch (err) {
        console.warn('加载图表数据失败:', err);
    }
}

/**
 * 更新图表数据
 */
function updateChartData(chartData) {
    if (!trendChart || !chartData) return;
    
    trendChart.data.labels = chartData.labels;
    trendChart.data.datasets[0].data = chartData.values;
    trendChart.update('active');
}

/**
 * 初始化所有动态数据
 */
async function initDashboardData() {
    try {
        await Promise.allSettled([
            loadDashboardStats(),
            loadServiceStatus(),
            loadHotlistPreview(),
            loadChartData('week'),
            loadRecentEntries()
        ]);
    } finally {
        try {
            document.body.classList.remove('loading');
            const overlay = document.querySelector('.loading-overlay,.page-loading,#pageLoading,#globalLoading');
            if (overlay) overlay.style.display = 'none';
        } catch (e) {}
    }
}

/**
 * 加载并渲染最近入库
 */
async function loadRecentEntries() {
    try {
        const result = await DashboardLoader.loadRecent(12);
        if (result && result.data && (result.data.ok || result.data.success)) {
            renderRecentEntries(result.data.items);
        }
    } catch (err) {
        console.warn('加载最近入库失败:', err);
    }
}

/**
 * 渲染最近入库海报卡片
 */
function renderRecentEntries(items) {
    const posterGrid = document.querySelector('.poster-grid');
    if (!posterGrid || !items || items.length === 0) return;
    
    // 生成海报卡片 HTML
    const cardsHtml = items.slice(0, 12).map(item => {
        const posterUrl = item.poster_url || item.web_cover_url || item.cover_url || 'https://image.tmdb.org/t/p/w342/placeholder.jpg';
        const title = item.display_title || item.text || '未知';
        const meta = item.display_meta_line || '';
        const isAdult = item.is_adult;
        const detailUrl = item.detail_url || item.adult_detail_url || '#';
        
        // 解析媒体类型标签
        const mediaType = (item.media_type || '').toLowerCase();
        let typeTag = '';
        if (mediaType === 'movie') typeTag = '电影';
        else if (mediaType === 'episode') typeTag = '剧集';
        else if (mediaType === 'series') typeTag = '剧集';
        
        return `
            <div class="poster-card" ${detailUrl !== '#' ? `onclick="window.open('${detailUrl}', '_blank')"` : ''}>
                <div class="poster-thumb" style="background-image: url('${posterUrl}')"></div>
                <div class="poster-info">
                    <div class="poster-name">${isAdult ? '🔞 ' : ''}${escapeHtml(title)}</div>
                    <div class="poster-meta">${escapeHtml(meta)}</div>
                    <div class="poster-tags">
                        ${typeTag ? `<span class="poster-tag">${typeTag}</span>` : ''}
                    </div>
                </div>
            </div>
        `;
    }).join('');
    
    posterGrid.innerHTML = cardsHtml;
}

/**
 * HTML 转义
 */
function escapeHtml(text) {
    if (!text) return '';
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// 页面加载时动画
document.addEventListener('DOMContentLoaded', () => {
    // 初始化动态数据（替代硬编码数据）
    if (typeof DashboardLoader !== 'undefined') {
        initDashboardData();
        // 服务状态刷新按钮
        setupServiceRefreshButton();
    } else {
        // 降级：使用静态数据动画
        const statValues = document.querySelectorAll('.hero-stat-value');
        statValues.forEach(el => {
            const text = el.textContent.replace(/[^0-9]/g, '');
            const num = parseInt(text) || 0;
            if (num > 0) {
                let suffix = '';
                if (el.innerHTML.includes('<span>')) {
                    const suffixEl = el.querySelector('span');
                    suffix = suffixEl ? suffixEl.outerHTML : '';
                }
                animateValue(el, 0, num, 1500);
                if (suffix) {
                    setTimeout(() => {
                        el.innerHTML = num.toLocaleString() + suffix;
                    }, 1600);
                }
            }
        });
    }

    // 存储条动画
    setTimeout(() => {
        const storageFill = document.querySelector('.storage-fill');
        if (storageFill) storageFill.style.width = '40%';
    }, 500);

    // 推送记录滚动（基于后端渲染的真实数据，不再写死假消息）
    const pushMini = document.querySelector('.push-mini');
    if (pushMini) {
        const seedRows = Array.from(pushMini.querySelectorAll('.push-row'));
        const messages = seedRows
            .map(r => (r.textContent || '').replace(/\s+刚刚$|\s+\d+分钟前$|\s+\d+小时前$|\s+\d+天前$/g, '').trim())
            .filter(Boolean);
        let msgIndex = 0;
        if (messages.length > 0) {
            setInterval(() => {
                const newItem = document.createElement('div');
                newItem.className = 'push-row';
                newItem.innerHTML = `<span class="push-dot-mini"></span>${messages[msgIndex]}<span class="push-ago">刚刚</span>`;
                pushMini.insertBefore(newItem, pushMini.firstChild);
                if (pushMini.children.length > 4) {
                    pushMini.removeChild(pushMini.lastChild);
                }
                msgIndex = (msgIndex + 1) % messages.length;
            }, 5000);
        }
    }

    // 服务状态刷新按钮
    setupServiceRefreshButton();
});

// 全局图表实例
var trendChart = null;

var _trendChartThemeObserver = null;

// 图表初始化（按需加载 Chart.js）
function initCharts() {
    const trendChartEl = document.getElementById('trendChart');
    const ctx = trendChartEl ? trendChartEl.getContext('2d') : null;
    if (!ctx || !window.Chart) return;
    
    const rootStyles = getComputedStyle(document.documentElement);
    const accentColor = rootStyles.getPropertyValue('--accent').trim() || '#e85d04';
    const accent2Color = rootStyles.getPropertyValue('--accent2').trim() || '#ffba08';
    const tickColor = rootStyles.getPropertyValue('--text-muted').trim() || rootStyles.getPropertyValue('--muted').trim() || '#666';
    const gridColor = document.documentElement.dataset.theme === 'light'
        ? 'rgba(0,0,0,0.08)'
        : 'rgba(255,255,255,0.06)';
    const gradient = ctx.createLinearGradient(0, 0, 0, 160);
    gradient.addColorStop(0, accentColor);
    gradient.addColorStop(1, accent2Color);

    trendChart = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: ['周一', '周二', '周三', '周四', '周五', '周六', '周日'],
            datasets: [{
                data: [3, 5, 2, 8, 4, 6, 2],
                backgroundColor: gradient,
                borderRadius: 8,
                barThickness: 28,
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: { color: tickColor, font: { size: 11, family: 'Outfit' } }
                },
                y: {
                    grid: { 
                        color: gridColor, 
                        drawBorder: false 
                    },
                    ticks: { color: tickColor, font: { size: 11, family: 'Outfit' }, stepSize: 2 },
                    beginAtZero: true
                }
            },
            animation: {
                duration: 1500,
                easing: 'easeOutQuart'
            }
        }
    });

    if (!_trendChartThemeObserver) {
        _trendChartThemeObserver = new MutationObserver(() => {
            if (!trendChart) return;
            const styles = getComputedStyle(document.documentElement);
            const nextTickColor = styles.getPropertyValue('--text-muted').trim() || styles.getPropertyValue('--muted').trim() || '#666';
            const nextGridColor = document.documentElement.dataset.theme === 'light'
                ? 'rgba(0,0,0,0.08)'
                : 'rgba(255,255,255,0.06)';
            trendChart.options.scales.x.ticks.color = nextTickColor;
            trendChart.options.scales.y.ticks.color = nextTickColor;
            trendChart.options.scales.y.grid.color = nextGridColor;
            trendChart.update();
        });
        _trendChartThemeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    }

    // 图表周/月切换 - 使用 API 数据
    document.querySelectorAll('.chart-tab').forEach(tab => {
        tab.addEventListener('click', () => {
            document.querySelectorAll('.chart-tab').forEach(t => t.classList.remove('active'));
            tab.classList.add('active');
            
            const range = tab.dataset.range;
            
            // 使用 API 加载数据
            if (typeof loadChartData === 'function') {
                loadChartData(range);
            } else {
                // 降级：使用静态数据
                const weekData = {
                    labels: ['周一', '周二', '周三', '周四', '周五', '周六', '周日'],
                    data: [3, 5, 2, 8, 4, 6, 2]
                };
                const monthData = {
                    labels: ['第1周', '第2周', '第3周', '第4周'],
                    data: [18, 24, 32, 26]
                };
                const chartData = range === 'week' ? weekData : monthData;
                
                trendChart.data.labels = chartData.labels;
                trendChart.data.datasets[0].data = chartData.data;
                trendChart.update('active');
            }
        });
    });
}

// 键盘快捷键
document.addEventListener('keydown', (e) => {
    if (e.key === '/' && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        const searchInput = document.querySelector('.search-box input');
        if (searchInput) searchInput.focus();
    }
});

// 饼状图 - 本周入库分布（从页面元素读取数据）
function initLibraryChart() {
    const libraryChartEl = document.getElementById('libraryChart');
    const libraryCtx = libraryChartEl ? libraryChartEl.getContext('2d') : null;
    if (!libraryCtx || !window.Chart) return;
    
    // 从页面元素读取数据
    const legendItems = document.querySelectorAll('.pie-legend .legend-item b');
    let movieCount = 0, seriesCount = 0, otherCount = 0;
    
    if (legendItems.length >= 3) {
        movieCount = parseInt(legendItems[0].textContent) || 0;
        seriesCount = parseInt(legendItems[1].textContent) || 0;
        otherCount = parseInt(legendItems[2].textContent) || 0;
    }
    
    // 如果没有数据，显示占位
    const total = movieCount + seriesCount + otherCount;
    const chartData = total > 0 
        ? [movieCount, seriesCount, otherCount]
        : [1, 1, 1];  // 占位数据
    
    new Chart(libraryCtx, {
        type: 'doughnut',
        data: {
            labels: ['电影', '剧集', '其他'],
            datasets: [{
                data: chartData,
                backgroundColor: total > 0 
                    ? ['#e85d04', '#3b82f6', '#22c55e']
                    : ['#444', '#555', '#666'],  // 无数据时灰色
                borderWidth: 0,
                hoverOffset: 4
            }]
        },
        options: {
            responsive: false,
            cutout: '60%',
            plugins: {
                legend: { display: false }
            }
        }
    });
}

// 加载 Chart.js 并初始化图表
document.addEventListener('DOMContentLoaded', () => {
    if (typeof loadChartJS === 'function') {
        loadChartJS().then(() => {
            initCharts();
            initLibraryChart();
        }).catch(err => {
            console.warn('Chart.js 加载失败:', err);
        });
    } else {
        try {
            initCharts();
            initLibraryChart();
        } catch (e) {
            console.warn('Chart init failed:', e);
        }
    }
});

// 主题色配置
const posterThemes = [
    { accent: '#e85d04', accent2: '#ffba08', name: '沙漠金' },
    { accent: '#f97316', accent2: '#fb923c', name: '爆炸橙' },
    { accent: '#3b82f6', accent2: '#60a5fa', name: '星空蓝' },
    { accent: '#10b981', accent2: '#34d399', name: '阴郁绿' },
    { accent: '#06b6d4', accent2: '#22d3ee', name: '梦境青' },
    { accent: '#8b5cf6', accent2: '#a78bfa', name: '自由紫' }
];
const themes = posterThemes;

let currentTheme = 0;
const themeIndicator = document.createElement('div');
themeIndicator.className = 'theme-indicator';
themeIndicator.innerHTML = '<span class="theme-name">沙漠金</span><div class="theme-dots"></div>';
const contentEl = document.querySelector('.content');
if (contentEl) contentEl.appendChild(themeIndicator);

// 创建主题指示点
themes.forEach((_, i) => {
    const dot = document.createElement('span');
    dot.className = 'theme-dot' + (i === 0 ? ' active' : '');
    dot.onclick = () => switchTheme(i);
    themeIndicator.querySelector('.theme-dots').appendChild(dot);
});

function switchTheme(index) {
    currentTheme = index;
    const theme = themes[index];
    
    // 更新CSS变量
    document.documentElement.style.setProperty('--accent', theme.accent);
    document.documentElement.style.setProperty('--accent2', theme.accent2);
    document.documentElement.style.setProperty('--accent-glow', theme.accent + '33');
    
    // 更新柱状图颜色
    if (trendChart) {
        const chartCanvas = document.getElementById('trendChart');
        if (chartCanvas) {
            const chartCtx = chartCanvas.getContext('2d');
            const newGradient = chartCtx.createLinearGradient(0, 0, 0, 160);
            newGradient.addColorStop(0, theme.accent);
            newGradient.addColorStop(1, theme.accent2);
            trendChart.data.datasets[0].backgroundColor = newGradient;
            trendChart.update();
        }
    }
    
    // 更新指示器
    document.querySelectorAll('.theme-dot').forEach((d, i) => {
        d.classList.toggle('active', i === index);
    });
    themeIndicator.querySelector('.theme-name').textContent = theme.name;
}

// 每15秒自动切换主题
setInterval(() => {
    switchTheme((currentTheme + 1) % themes.length);
}, 15000);

// 海报墙动态数据和随机切换动画
const posterWall = document.getElementById('posterWall');
let dynamicPosters = []; // 存储从 API 获取的海报

function getPosterWallColumns() {
    const width = window.innerWidth || document.documentElement.clientWidth || 1200;
    if (width <= 480) return 3;
    if (width <= 768) return 4;
    if (width <= 1200) return 6;
    return 8;
}

function getPosterWallTargetCount() {
    const columns = getPosterWallColumns();
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight || 900;
    const baseRows = Math.ceil(viewportHeight / 220) + 2;
    return Math.max(columns * baseRows, 24);
}

function ensurePosterWallSlots(count) {
    if (!posterWall) return [];

    const currentImages = Array.from(posterWall.querySelectorAll('img'));
    if (currentImages.length < count) {
        const frag = document.createDocumentFragment();
        for (let i = currentImages.length; i < count; i++) {
            const img = document.createElement('img');
            img.alt = '';
            img.loading = 'lazy';
            frag.appendChild(img);
        }
        posterWall.appendChild(frag);
    } else if (currentImages.length > count) {
        currentImages.slice(count).forEach((img) => img.remove());
    }

    return Array.from(posterWall.querySelectorAll('img'));
}

function renderPosterWall(posters) {
    if (!posterWall) return;

    const targetCount = getPosterWallTargetCount();
    const filledPosters = fillPosters(posters, targetCount);
    const posterImages = ensurePosterWallSlots(targetCount);

    posterImages.forEach((img, index) => {
        const nextSrc = filledPosters[index];
        if (nextSrc && img.src !== nextSrc) {
            img.src = nextSrc;
        }
    });
}

/**
 * 加载海报墙数据
 */
async function loadPosterWall() {
    if (!posterWall) return;

    const targetCount = getPosterWallTargetCount();
    try {
        const result = await DashboardLoader.loadPosters(targetCount);
        if (result.data && result.data.length > 0) {
            dynamicPosters = fillPosters(result.data, targetCount);
        } else {
            dynamicPosters = fillPosters(DEFAULT_POSTERS, targetCount);
        }
    } catch (err) {
        console.warn('加载海报墙数据失败:', err);
        // 使用默认海报
        dynamicPosters = fillPosters(DEFAULT_POSTERS, targetCount);
    }

    renderPosterWall(dynamicPosters);
}

// 初始化海报墙
if (posterWall) {
    const syncPosterWallLayout = () => {
        const posterPool = dynamicPosters.length > 0 ? dynamicPosters : DEFAULT_POSTERS;
        renderPosterWall(posterPool);
    };

    // 先按默认图填满，避免首屏空白
    syncPosterWallLayout();

    // 加载动态海报
    if (typeof DashboardLoader !== 'undefined') {
        loadPosterWall();
    }

    let resizeTimer = null;
    window.addEventListener('resize', () => {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(syncPosterWallLayout, 180);
    });

    function shufflePoster() {
        const posterImages = posterWall.querySelectorAll('img');
        if (!posterImages.length) return;

        const randomIndex = Math.floor(Math.random() * posterImages.length);
        // 优先使用动态海报，否则使用默认海报
        const posterPool = dynamicPosters.length > 0 ? dynamicPosters : DEFAULT_POSTERS;
        const randomPoster = posterPool[Math.floor(Math.random() * posterPool.length)];
        const img = posterImages[randomIndex];
        if (!img || !randomPoster) return;

        img.classList.add('fade-out');
        setTimeout(() => {
            img.src = randomPoster;
            img.classList.remove('fade-out');
        }, 800);
    }

    // 每3秒随机切换一张海报
    setInterval(shufflePoster, 3000);
}
