<script setup lang="ts">
// features/dashboard/DashboardPage.vue —— 总览首页（旧版视觉还原）
// DOM 蓝本：commit 9c97165e templates/pages/admin_dashboard.html
// 区块：hero-bg poster-wall / hero 左 3 stat + 右双面板 / section flex-grid (chart+recent + services+pie)

import { onMounted, onBeforeUnmount, computed } from 'vue'
import '@/styles/shared-base.css'
import './dashboard.css'

import ServiceCard from './components/ServiceCard.vue'
import HotlistMini from './components/HotlistMini.vue'
import RecentList from './components/RecentList.vue'
import TrendBar from './charts/TrendBar.vue'
import LibraryDonut from './charts/LibraryDonut.vue'

import { useDashboardStore } from './store'
import { useMediaBackendCard } from './mediaBackend'
import { useAppStore } from '@/stores/app'
import { useCountUp } from '@/composables/useCountUp'
import type { ChartRange, ServiceState } from './api'

const store = useDashboardStore()
const appStore = useAppStore()

const stats = computed(() => store.stats.data)

// hero 三个统计数字 count-up：first paint 后从 0 平滑滚到目标（尊重 reduce-motion）
const mediaTotalDisplay = useCountUp(() => stats.value?.media_total ?? 0)
const weeklyAdditionsDisplay = useCountUp(() => stats.value?.weekly_additions ?? 0)
const hotlistCountDisplay = useCountUp(() => stats.value?.hotlist_count ?? 0)
const services = computed(() => store.services.data)
const hotlistSubs = computed(() => store.hotlist.data?.subscriptions ?? [])
const recentItems = computed(() => store.recent.data?.items ?? [])
const chartData = computed(() => store.chart.data)
const breakdown = computed(() => stats.value?.weekly_breakdown ?? null)
const home = computed(() => store.home.data)
const posterWallUrls = computed(() => home.value?.poster_wall_urls ?? [])
void posterWallUrls.value // 保留供 auth 页 fetchDashboardHomePosters 复用，GlobalBackground 独立拉取

function visibleText(value: unknown): string {
  const text = String(value || '').trim()
  return text && text !== '--' ? text : ''
}

const featuredPick = computed(() => {
  const current = home.value?.featured_pick
  return visibleText(current?.name) ? current : null
})
const upcomingItems = computed(() =>
  (home.value?.upcoming_items ?? []).filter((item) => visibleText(item.name)),
)
const watchingItems = computed(() =>
  (home.value?.watching_items ?? []).filter((item) => visibleText(item.name)),
)
const pushItems = computed(() =>
  (home.value?.push_items ?? []).filter((item) => visibleText(item.text)),
)

// 保留原固定状态；Forward / Rex 客户端连接须单独验证，不代表服务探测结果。
const forwardState: ServiceState = { status: 'online', detail: '运行中' }

// 原生媒体后端可用时多一张「媒体后端」卡（/api/media/health），点进任务中心；MediaHelp 卡照旧
const {
  visible: mediaBackendVisible,
  state: mediaBackendState,
  refresh: refreshMediaBackend,
} = useMediaBackendCard()

function setRange(range: ChartRange): void {
  store.setChartRange(range)
}

function refreshServicesAction(): void {
  void store.refreshServices({ refresh: true })
  void refreshMediaBackend()
}

// `body.dashboard-home-frame { ... }` 在 base.css/responsive.css 控制首页全屏背景与海报墙
// 高度，build-legacy-css 保留 body.X 选择器，所以这里也对齐旧版把 marker 写到真实 body。
let accentTimer: ReturnType<typeof setInterval> | undefined

onMounted(() => {
  document.body.classList.add('dashboard-home-frame')
  void store.loadAll()
  // 尊重 prefers-reduced-motion：不自动轮换 accent 配色（JS 驱动的周期变色，全局 CSS 压不住）
  const reduceMotion =
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  if (!reduceMotion) {
    accentTimer = setInterval(() => appStore.cycleAccent(), 15000)
  }
})
onBeforeUnmount(() => {
  document.body.classList.remove('dashboard-home-frame')
  if (accentTimer) clearInterval(accentTimer)
  store.dispose()
})
</script>

<template>
  <div class="legacy-page legacy-page-dashboard is-ready">
    <div class="hero-overlay"></div>

    <div class="content admin-dashboard-content">
      <!-- Hero -->
      <section class="hero">
        <div class="hero-content">
          <div class="hero-left">
            <h1>你的<span>私人</span>影视库</h1>
            <p>
              自动追踪 Emby 入库，实时推送 Telegram 通知，一键订阅豆瓣热榜，智能解析 115 分享链接。
            </p>
            <div class="hero-stats">
              <div class="hero-stat">
                <div class="hero-stat-value">{{ mediaTotalDisplay }}</div>
                <div class="hero-stat-label">媒体总数</div>
              </div>
              <div class="hero-stat">
                <div class="hero-stat-value">{{ weeklyAdditionsDisplay }}<span>+</span></div>
                <div class="hero-stat-label">本周入库</div>
              </div>
              <div class="hero-stat">
                <div class="hero-stat-value">{{ hotlistCountDisplay }}</div>
                <div class="hero-stat-label">热榜订阅</div>
              </div>
            </div>
          </div>

          <!-- 右侧双面板 -->
          <div class="hero-right-panels">
            <!-- 左面板 -->
            <div class="hero-right-panel">
              <div class="hero-panel-section">
                <div class="panel-title">今日精选</div>
                <div v-if="featuredPick" class="featured-pick">
                  <div
                    v-if="featuredPick?.poster"
                    class="pick-poster"
                    :style="{ backgroundImage: `url(${featuredPick.poster})` }"
                    role="img"
                    :aria-label="featuredPick?.name ?? '今日精选海报'"
                  ></div>
                  <div class="pick-info">
                    <div class="pick-badge">TOP 1</div>
                    <div class="pick-name">{{ featuredPick?.name ?? '—' }}</div>
                    <div class="pick-desc">{{ featuredPick?.desc ?? '' }}</div>
                  </div>
                </div>
              </div>
              <div class="hero-panel-section">
                <div class="panel-title">即将更新</div>
                <div class="upcoming-items">
                  <div v-for="(it, i) in upcomingItems" :key="i" class="upcoming-row">
                    <span class="upcoming-dot" :class="{ today: it.is_today }"></span>
                    <span class="upcoming-name">{{ it.name }}</span>
                    <span class="upcoming-time">{{ it.time_label }}</span>
                  </div>
                </div>
              </div>
              <div class="hero-panel-section">
                <div class="panel-title">正在追剧</div>
                <div class="watching-items">
                  <div v-for="(it, i) in watchingItems" :key="i" class="watching-row">
                    <span class="watching-name">{{ it.name }}</span>
                    <div class="watching-progress">
                      <div class="watching-bar" :style="{ width: it.progress + '%' }"></div>
                    </div>
                    <span class="watching-ep">{{ it.ep_label }}</span>
                  </div>
                </div>
              </div>
            </div>
            <!-- 右面板 -->
            <div class="hero-right-panel">
              <div class="hero-panel-section">
                <div class="panel-title">热榜订阅</div>
                <HotlistMini :subscriptions="hotlistSubs" />
              </div>
              <div class="hero-panel-section">
                <div class="panel-title">推送记录</div>
                <div class="push-mini">
                  <div v-for="(it, i) in pushItems" :key="i" class="push-row">
                    <span class="push-dot-mini"></span>
                    <span class="push-text" :title="it.text">{{ it.text }}</span>
                    <span class="push-ago">{{ it.ago }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- Main Content Grid -->
      <section class="section">
        <div class="flex-grid">
          <!-- Left Column -->
          <div class="main-col">
            <!-- Chart -->
            <div class="card card-chart">
              <div class="card-header">
                <h2 class="card-title">
                  <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
                    <path
                      d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z"
                    />
                  </svg>
                  入库趋势
                </h2>
                <div class="chart-tabs">
                  <button
                    type="button"
                    class="chart-tab"
                    :class="{ active: store.chartRange === 'week' }"
                    @click="setRange('week')"
                  >
                    周
                  </button>
                  <button
                    type="button"
                    class="chart-tab"
                    :class="{ active: store.chartRange === 'month' }"
                    @click="setRange('month')"
                  >
                    月
                  </button>
                </div>
              </div>
              <TrendBar :labels="chartData?.labels ?? []" :values="chartData?.values ?? []" />
            </div>

            <!-- Recent -->
            <div class="card card-recent" id="recentSection">
              <div class="card-header">
                <h2 class="card-title">
                  <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
                    <path d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                  最近入库
                </h2>
                <RouterLink class="view-all" id="recentViewAllLink" to="/admin/dedup/monitor"
                  >查看全部 →</RouterLink
                >
              </div>
              <RecentList :items="recentItems" />
            </div>
          </div>

          <!-- Right Sidebar -->
          <div class="side-col">
            <!-- 服务状态 -->
            <div class="card">
              <div class="card-title small card-title-row">
                <h2 class="card-title-text">服务状态</h2>
                <button
                  id="btnRefreshServices"
                  class="icon-btn"
                  title="刷新服务状态"
                  type="button"
                  aria-label="刷新服务状态"
                  @click="refreshServicesAction"
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  >
                    <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                    <polyline points="21 3 21 9 15 9" />
                  </svg>
                </button>
              </div>
              <div class="service-posters">
                <ServiceCard service-key="emby" label="Emby" :state="services?.emby ?? null" />
                <ServiceCard
                  service-key="telegram"
                  label="TG Bot"
                  :state="services?.telegram ?? null"
                />
                <ServiceCard
                  service-key="cloud115"
                  label="115云盘"
                  :state="services?.cloud115 ?? null"
                />
                <ServiceCard
                  service-key="mediahelp"
                  label="MediaHelp"
                  :state="services?.mediahelp ?? null"
                />
                <ServiceCard
                  service-key="forward"
                  label="Forward / Rex 订阅桥"
                  :state="forwardState"
                />
                <RouterLink
                  v-if="mediaBackendVisible"
                  to="/admin/tasks"
                  class="service-link"
                  data-test="media-backend-card"
                  title="打开任务中心"
                >
                  <ServiceCard service-key="media" label="媒体后端" :state="mediaBackendState" />
                </RouterLink>
              </div>
              <p class="service-note">订阅桥客户端连接请分别在 Forward / Rex 中验证。</p>
            </div>

            <!-- Emby库饼状图 -->
            <div class="card">
              <h2 class="card-title small">本周入库分布</h2>
              <LibraryDonut :data="breakdown" />
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* DashboardPage 主页私有样式（从 dashboard.css 迁入，去 .legacy-page-dashboard 前缀）。
   .card/.hero/.section/.modal-overlay 等共享 base 类与 .poster-grid 留全局；
   .main-col/.side-col .card 后代中的 .card 为 DashboardPage 直接子元素，scoped 无需 :deep。 */
.flex-grid {
  display: flex;
  align-items: stretch;
  gap: 20px;
}
.main-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.side-col {
  width: 340px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.main-col .card:last-child,
.side-col .card:last-child {
  flex: 1;
}
@media (max-width: 900px) {
  .flex-grid {
    flex-direction: column;
  }
  .side-col {
    width: 100%;
    flex-direction: row;
    flex-wrap: wrap;
  }
  .side-col .card {
    flex: 1 1 260px;
  }
}
/* 卡片容器/标题/查看全部私有样式（.card-chart min-width 死代码留全局；.card 基样共享留全局）。 */
.card-recent {
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.card-title-row {
  gap: 10px;
}
/* 服务状态卡标题：h2 语义，但视觉随 .card-title.small 容器（font 由父继承，去除 UA h2 默认尺寸） */
.card-title-text {
  font: inherit;
  color: inherit;
  margin: 0;
}
.view-all {
  font-size: var(--fs-md);
  color: var(--accent-text);
}
.view-all:hover {
  text-decoration: underline;
}
/* upcoming/watching/push 列表行私有样式。.push-row/.push-ago 原与 .upcoming-row/.watching-row 跨成员逗号共组，
   拆组后共享声明体复制进本块；全局 dashboard.css 保留 .upcoming-row/.watching-row/.upcoming-time/.watching-ep。 */
.push-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-md);
}
.push-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.push-row:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}
.push-dot-mini {
  width: 6px;
  height: 6px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: var(--accent);
}
.push-ago {
  flex: 0 0 auto;
  font-size: var(--fs-base);
  color: var(--muted);
  margin-left: auto;
  white-space: nowrap;
}
.upcoming-dot {
  width: 8px;
  height: 8px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.28);
}
.upcoming-dot.today {
  background: var(--accent);
  box-shadow: 0 0 10px var(--accent-glow);
}
.upcoming-name {
  flex: 1;
  min-width: 0;
  font-size: 15px;
  font-weight: 500;
}
.watching-name {
  flex: 1;
  min-width: 0;
  font-size: var(--fs-md);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.watching-progress {
  flex: 0 0 84px;
  height: 6px;
  border-radius: 999px;
  overflow: hidden;
  background: rgba(255, 255, 255, 0.1);
}
.watching-bar {
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
}
/* hero 区私有样式：stats/stat(+分隔线)/right-panel(玻璃面板)/panel-section/featured-pick。
   .hero-right-panel 的 position/z-index 与 backdrop 关闭原与共享 .card/.hero 等逗号共组，拆出复制进本块。 */
.hero-stats {
  display: flex;
  gap: 56px;
}
.hero-stat {
  position: relative;
  min-width: 0;
}
.hero-stat::after {
  content: '';
  position: absolute;
  top: 50%;
  right: -28px;
  width: 1px;
  height: 40px;
  transform: translateY(-50%);
  background: var(--border);
}
.hero-stat:last-child::after {
  display: none;
}
.hero-stat-value {
  font-size: 52px;
  font-weight: 700;
  line-height: 1;
  background: linear-gradient(180deg, #fff 0%, rgba(255, 255, 255, 0.72) 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
.hero-stat-value span {
  font-size: 28px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
:root[data-theme='light'] .hero-stat-value {
  background: linear-gradient(180deg, var(--text-strong) 0%, rgba(15, 23, 42, 0.72) 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
.hero-stat-label {
  margin-top: 8px;
  font-size: var(--fs-base);
  letter-spacing: 1px;
  text-transform: uppercase;
  color: var(--muted);
}
.hero-right-panels {
  display: flex;
  gap: 16px;
  flex-shrink: 0;
}
.hero-right-panel {
  position: relative;
  z-index: var(--z-card);
  width: 280px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--glass-border-strong);
  background: var(--glass-bg-strong);
  backdrop-filter: blur(var(--glass-blur-strong));
  -webkit-backdrop-filter: blur(var(--glass-blur-strong));
  box-shadow: var(--shadow-sm);
}
.hero-panel-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--border);
}
.hero-panel-section:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}
.featured-pick {
  display: flex;
  gap: 12px;
  padding: 16px;
  border-radius: 12px;
  background: var(--panel-muted-bg);
  border: 1px solid var(--border);
}
/* 左侧竖版海报缩略图（有 poster 才渲染），与海报站气质对齐 */
.pick-poster {
  flex: 0 0 56px;
  align-self: flex-start;
  width: 56px;
  aspect-ratio: 2 / 3;
  border-radius: 8px;
  background-size: cover;
  background-position: center;
  box-shadow: var(--shadow-sm);
}
.pick-info {
  min-width: 0;
  flex: 1;
}
.pick-badge {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  margin-bottom: 10px;
  border-radius: 6px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: var(--text-on-accent);
  font-size: var(--fs-sm);
  font-weight: 700;
}
.pick-name {
  margin-bottom: 4px;
  font-size: 20px;
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* 简介收敛到 4 行，避免整段 300 字剧情把面板撑爆 */
.pick-desc {
  font-size: var(--fs-base);
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 4;
  line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
@media (max-width: 1200px) {
  .hero-right-panels {
    width: 100%;
  }
  .hero-right-panel {
    flex: 1 1 0;
    width: auto;
  }
}
@media (max-width: 768px), (prefers-reduced-transparency: reduce) {
  .hero-right-panel {
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }
}
@media (max-width: 768px) {
  .hero-stats {
    flex-wrap: wrap;
    gap: 16px;
  }
  .hero-stat {
    min-width: 45%;
  }
  .hero-stat::after {
    display: none;
  }
  .hero-right-panels {
    flex-direction: column;
  }
}
@media (max-width: 480px) {
  .hero-stat {
    min-width: 100%;
  }
}
/* 服务海报网格 / 入库趋势图 tab / hero 遮罩层私有样式。
   .service-posters ≤480px 原与共享 .poster-grid 逗号共组，拆出复制进本块；.poster-grid 留全局。 */
.service-posters {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.service-link {
  display: block;
  color: inherit;
  text-decoration: none;
  border-radius: 12px;
}
.service-link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.service-note {
  margin: 12px 0 0;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.chart-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
  padding: 2px;
  border-radius: 999px;
  border: 1px solid var(--tile-border);
  background: var(--panel-muted-bg);
}
.chart-tab {
  min-width: 34px;
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted);
  font-size: var(--fs-xs);
  font-weight: 600;
}
.chart-tab:hover {
  color: var(--text);
}
.chart-tab.active {
  color: var(--text-strong);
  background: var(--surface-2);
  border-color: var(--border-strong);
}
.hero-overlay {
  position: fixed;
  inset: 0;
  z-index: 1;
  pointer-events: none;
  background:
    linear-gradient(
      105deg,
      rgba(8, 8, 8, 0.62) 0%,
      rgba(8, 8, 8, 0.22) 48%,
      rgba(8, 8, 8, 0.04) 100%
    ),
    linear-gradient(
      180deg,
      rgba(8, 8, 8, 0.04) 0%,
      rgba(8, 8, 8, 0.28) 50%,
      rgba(8, 8, 8, 0.82) 82%
    );
}
:root[data-theme='light'] .hero-overlay {
  background: transparent;
}
@media (max-width: 768px) {
  .service-posters {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 480px) {
  .service-posters {
    grid-template-columns: 1fr;
  }
}
.card-chart {
  min-width: 0;
}
</style>
