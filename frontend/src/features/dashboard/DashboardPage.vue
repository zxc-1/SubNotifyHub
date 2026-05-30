<script setup lang="ts">
// features/dashboard/DashboardPage.vue —— 总览首页（旧版视觉还原）
// DOM 蓝本：commit 9c97165e templates/pages/admin_dashboard.html
// 区块：hero-bg poster-wall / hero 左 3 stat + 右双面板 / section flex-grid (chart+recent + services+pie)

import { onMounted, onBeforeUnmount, computed, ref } from 'vue'
import '@/styles/shared-base.css'
import './dashboard.css'

import ServiceCard from './components/ServiceCard.vue'
import HotlistMini from './components/HotlistMini.vue'
import RecentList from './components/RecentList.vue'
import TrendBar from './charts/TrendBar.vue'
import LibraryDonut from './charts/LibraryDonut.vue'

import { useDashboardStore } from './store'
import { useAppStore } from '@/stores/app'
import type { ChartRange } from './api'

const store = useDashboardStore()
const appStore = useAppStore()

const stats = computed(() => store.stats.data)
const services = computed(() => store.services.data)
const hotlistSubs = computed(() => store.hotlist.data?.subscriptions ?? [])
const recentItems = computed(() => store.recent.data?.items ?? [])
const chartData = computed(() => store.chart.data)
const breakdown = computed(() => stats.value?.weekly_breakdown ?? null)
const home = computed(() => store.home.data)
const posterWallUrls = computed(() => home.value?.poster_wall_urls ?? [])
const featuredPick = computed(() => home.value?.featured_pick ?? null)
const upcomingItems = computed(() => home.value?.upcoming_items ?? [])
const watchingItems = computed(() => home.value?.watching_items ?? [])
const pushItems = computed(() => home.value?.push_items ?? [])

function setRange(range: ChartRange): void {
  store.setChartRange(range)
}

function refreshServicesAction(): void {
  void store.refreshServices({ refresh: true })
}

// dashboard.bundle.css 用 `.legacy-page-dashboard:not(.is-ready) .content { display: none }`
// 隐藏未就绪的页面；旧版 ESM 在 mount 后给 body 加 is-ready，这里改在 wrapper 上同步切换
const isReady = ref(false)

// `body.dashboard-home-frame { ... }` 在 base.css/responsive.css 控制首页全屏背景与海报墙
// 高度，build-legacy-css 保留 body.X 选择器，所以这里也对齐旧版把 marker 写到真实 body。
let accentTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  document.body.classList.add('dashboard-home-frame')
  void store.loadAll()
  isReady.value = true
  // 首页 accent 自动轮播（legacy 行为：每 15 秒切换强调色）
  accentTimer = setInterval(() => appStore.cycleAccent(), 15000)
})
onBeforeUnmount(() => {
  document.body.classList.remove('dashboard-home-frame')
  if (accentTimer) clearInterval(accentTimer)
  store.dispose()
})
</script>

<template>
  <div
    class="legacy-page legacy-page-dashboard"
    :class="{ 'is-ready': isReady }"
  >
    <div class="hero-bg">
      <div class="poster-wall" id="posterWall" data-source="ssr">
        <img
          v-for="(u, i) in posterWallUrls"
          :key="i"
          :src="u"
          alt=""
          loading="lazy"
          decoding="async"
          referrerpolicy="no-referrer"
        />
      </div>
    </div>
    <div class="hero-overlay"></div>

    <div class="content admin-dashboard-content">
      <!-- Hero -->
      <section class="hero">
        <div class="hero-content">
          <div class="hero-left">
            <h1>你的<span>私人</span>影视库</h1>
            <p>自动追踪 Emby 入库，实时推送 Telegram 通知，一键订阅豆瓣热榜，智能解析 115 分享链接。</p>
            <div class="hero-stats">
              <div class="hero-stat">
                <div class="hero-stat-value">{{ stats?.media_total ?? 0 }}</div>
                <div class="hero-stat-label">媒体总数</div>
              </div>
              <div class="hero-stat">
                <div class="hero-stat-value">
                  {{ stats?.weekly_additions ?? 0 }}<span>+</span>
                </div>
                <div class="hero-stat-label">本周入库</div>
              </div>
              <div class="hero-stat">
                <div class="hero-stat-value">{{ stats?.hotlist_count ?? 0 }}</div>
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
                <div class="featured-pick">
                  <div class="pick-badge">TOP 1</div>
                  <div class="pick-name">{{ featuredPick?.name ?? '—' }}</div>
                  <div class="pick-desc">{{ featuredPick?.desc ?? '' }}</div>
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
                    <span class="push-dot-mini"></span>{{ it.text
                    }}<span class="push-ago">{{ it.ago }}</span>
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
                <div class="card-title">
                  <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
                    <path
                      d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z"
                    />
                  </svg>
                  入库趋势
                </div>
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
              <TrendBar
                :labels="chartData?.labels ?? []"
                :values="chartData?.values ?? []"
              />
            </div>

            <!-- Recent -->
            <div class="card card-recent" id="recentSection">
              <div class="card-header">
                <div class="card-title">
                  <svg fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24">
                    <path d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                  最近入库
                </div>
                <a class="view-all" id="recentViewAllLink" href="/admin/dedup">查看全部 →</a>
              </div>
              <RecentList :items="recentItems" />
            </div>
          </div>

          <!-- Right Sidebar -->
          <div class="side-col">
            <!-- 服务状态 -->
            <div class="card">
              <div class="card-title small card-title-row">
                <span>服务状态</span>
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
                <ServiceCard
                  service-key="emby"
                  label="Emby"
                  :state="services?.emby ?? null"
                />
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
                <div class="service-poster online">
                  <div class="service-poster-icon forward-icon">
                    <svg viewBox="0 0 24 24" fill="#FF6F00">
                      <circle cx="12" cy="12" r="11" fill="#FF6F00" />
                      <path
                        d="M8 12l4-4v3h4v2h-4v3l-4-4z"
                        fill="#fff"
                        transform="rotate(180 12 12)"
                      />
                    </svg>
                  </div>
                  <div class="service-poster-name">Forward</div>
                  <div class="service-poster-status">运行中</div>
                </div>
              </div>
            </div>

            <!-- Emby库饼状图 -->
            <div class="card">
              <div class="card-title small">本周入库分布</div>
              <LibraryDonut :data="breakdown" />
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
