<script setup lang="ts">
// components/HotlistChrome.vue —— 热榜 3 子页共享 chrome
// 旧版蓝本：templates/pages/admin_hotlist.html 顶部 hl-hero + tab-seg
// 区块：.legacy-page-hotlist > .hl-hero(KPI 4 + range seg) + .tab-seg-wrap(3 tab) + .hl-page > .hl-inner > <slot>

import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useHotlistStore } from '../store'
import AddSubModal from './AddSubModal.vue'
import type { AddSubscriptionInput } from '../api'
import { loadDeliveryPrefs, type DeliveryPrefs } from '../utils'

type Range = '24h' | '7d' | '30d'
const RANGE_MS: Record<Range, number> = {
  '24h': 24 * 3600 * 1000,
  '7d': 7 * 24 * 3600 * 1000,
  '30d': 30 * 24 * 3600 * 1000,
}
const RANGE_LABEL: Record<Range, string> = {
  '24h': '24h 新增',
  '7d': '7 天新增',
  '30d': '30 天新增',
}

const store = useHotlistStore()
const { subs, ignoreCounts, snapshots, addModal } = storeToRefs(store)

const route = useRoute()
const router = useRouter()

const range = ref<Range>('24h')

async function onSubmitAdd(input: AddSubscriptionInput): Promise<void> {
  await store.addSubscription(input)
  store.closeAddModal()
  void store.loadList()
}

const deliveryPrefs = ref<DeliveryPrefs>(loadDeliveryPrefs())

const kpiTotal = computed(() => subs.value.length)
const kpiActive = computed(
  () => subs.value.filter((s) => (s.filters?.notify_new_items ?? true) !== false).length,
)
const kpiIgnored = computed(() => {
  let total = 0
  for (const v of Object.values(ignoreCounts.value ?? {})) {
    total += Number(v) || 0
  }
  return total
})

const kpiNew = computed(() => {
  const since = Date.now() - RANGE_MS[range.value]
  let total = 0
  for (const snap of Object.values(snapshots.value ?? {})) {
    const items = snap?.last_items ?? []
    for (const it of items) {
      const raw = Number((it as Record<string, unknown>).discovered_at ?? (it as Record<string, unknown>).first_seen_ts ?? (it as Record<string, unknown>).ts ?? 0)
      if (!raw) continue
      const ms = raw < 1e12 ? raw * 1000 : raw
      if (ms >= since) total += 1
    }
    if (!items.length) {
      const lastTs = Number(snap?.last_success_ts ?? 0)
      const ms = lastTs < 1e12 ? lastTs * 1000 : lastTs
      if (lastTs && ms >= since) {
        total += Number((snap as Record<string, unknown>).new_items_count ?? 0) || 0
      }
    }
  }
  return total
})
const kpiNewLabel = computed(() => RANGE_LABEL[range.value])

interface TabDef {
  to: string
  label: string
  match: (path: string) => boolean
}
const TABS: TabDef[] = [
  {
    to: '/admin/hotlist',
    label: '我的订阅',
    match: (p) => p === '/admin/hotlist',
  },
  {
    to: '/admin/hotlist/builtins',
    label: '发现榜单',
    match: (p) => p.startsWith('/admin/hotlist/builtins'),
  },
  {
    to: '/admin/hotlist/defaults',
    label: '默认规则',
    match: (p) => p.startsWith('/admin/hotlist/defaults'),
  },
]

function isActive(tab: TabDef): boolean {
  return tab.match(route.path)
}
function gotoTab(tab: TabDef): void {
  if (isActive(tab)) return
  void router.push(tab.to)
}

function refreshList(): void {
  void store.loadList()
}
</script>

<template>
  <div class="legacy-page legacy-page-hotlist">
    <section class="hl-hero" aria-label="订阅状态概览">
      <div class="hl-hero-bg" aria-hidden="true"></div>
      <div class="hl-hero-left">
        <div class="live-indicator" aria-hidden="true">
          <span class="live-dot"></span><span>LIVE</span>
        </div>
        <div class="hl-hero-title">
          <h1>订阅指挥中心</h1>
          <p>豆瓣热榜订阅 · 自动过滤 · 增量推送</p>
        </div>
        <div class="hl-hero-kpis" role="group" aria-label="订阅统计">
          <span class="hl-hero-kpi"><b>{{ kpiTotal }}</b> 订阅</span>
          <span class="hl-hero-kpi-divider" aria-hidden="true"></span>
          <span class="hl-hero-kpi ok"><b>{{ kpiActive }}</b> 活跃</span>
          <span class="hl-hero-kpi-divider" aria-hidden="true"></span>
          <span class="hl-hero-kpi warn"><b>{{ kpiIgnored }}</b> 已忽略</span>
          <span class="hl-hero-kpi-divider" aria-hidden="true"></span>
          <span class="hl-hero-kpi accent"><b>{{ kpiNew }}</b> {{ kpiNewLabel }}</span>
        </div>
      </div>
      <div class="hl-hero-right">
        <div class="hl-hero-actions">
          <button
            type="button"
            class="btn btn-secondary btn-sm btn-refresh"
            title="刷新订阅数据"
            aria-label="刷新订阅数据"
            @click="refreshList"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>
          </button>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            aria-label="添加订阅"
            @click="store.openAddModal()"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="width:14px;height:14px"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
            <span class="btn-label">添加订阅</span>
          </button>
        </div>
        <div class="seg" role="group" aria-label="时间范围">
          <button
            type="button"
            class="seg-item"
            :class="{ active: range === '24h' }"
            data-value="24h"
            @click="range = '24h'"
          >
            24h
          </button>
          <button
            type="button"
            class="seg-item"
            :class="{ active: range === '7d' }"
            data-value="7d"
            @click="range = '7d'"
          >
            7 天
          </button>
          <button
            type="button"
            class="seg-item"
            :class="{ active: range === '30d' }"
            data-value="30d"
            @click="range = '30d'"
          >
            30 天
          </button>
        </div>
      </div>
    </section>

    <div class="tab-seg-wrap">
      <div class="tab-seg" role="tablist" aria-label="热榜订阅子页面">
        <button
          v-for="tab in TABS"
          :key="tab.to"
          type="button"
          class="tab-seg-btn"
          role="tab"
          :aria-selected="isActive(tab) ? 'true' : 'false'"
          @click="gotoTab(tab)"
        >
          <template v-if="tab.to === '/admin/hotlist'">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
          </template>
          <template v-else-if="tab.to === '/admin/hotlist/builtins'">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="10" />
              <path d="M2 12h20" />
              <path d="M12 2a14.5 14.5 0 0 0 0 20" />
              <path d="M12 2a14.5 14.5 0 0 1 0 20" />
            </svg>
          </template>
          <template v-else>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M3 6h18" />
              <path d="M7 12h10" />
              <path d="M11 18h6" />
            </svg>
          </template>
          {{ tab.label }}
        </button>
      </div>
    </div>

    <main class="hl-page">
      <div class="hl-inner">
        <slot />
      </div>
    </main>

    <AddSubModal
      :open="addModal.open"
      :pref-chat-id="store.prefChatId"
      :default-rules="store.defaultRules"
      :prefs="deliveryPrefs"
      @close="store.closeAddModal()"
      @submit="onSubmitAdd"
    />
  </div>
</template>
