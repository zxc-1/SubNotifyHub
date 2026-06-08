<script setup lang="ts">
// features/dedup/components/StatusHero.vue —— 监控状态条
// 旧版蓝本：static/admin_dedup/src/pages/monitor/statusHero.js
// .monitor-status-hero > .msh-row-top (.msh-left + .msh-right) + .msh-stripe

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import EventStripe from '../charts/EventStripe.vue'
import { useDedupStore } from '../store'
import type { MonitorLog } from '../api'
import { formatNumber, relativeTime } from '../utils'

const store = useDedupStore()
const { monitor } = storeToRefs(store)

const RANGE_OPTIONS = [
  { value: '24h', label: '24 小时' },
  { value: '7d', label: '7 天' },
  { value: '30d', label: '30 天' },
] as const

function tsOf(l: MonitorLog): number {
  if (typeof l.ts === 'number') return l.ts
  if (typeof l.timestamp === 'number') return l.timestamp
  if (typeof l.timestamp === 'string') {
    const t = Date.parse(l.timestamp)
    return Number.isFinite(t) ? t : 0
  }
  return 0
}

const rangeFiltered = computed<MonitorLog[]>(() => {
  const now = Date.now()
  const span =
    monitor.value.range === '7d'
      ? 7 * 86_400_000
      : monitor.value.range === '30d'
        ? 30 * 86_400_000
        : 86_400_000
  const start = now - span
  return monitor.value.logs.filter((l) => {
    const t = tsOf(l)
    if (!t) return false
    const ms = t < 1e12 ? t * 1000 : t
    return ms >= start && ms <= now
  })
})

const enabled = computed(() => !!monitor.value.config?.enabled)
const total = computed(() => rangeFiltered.value.length)
const autoCount = computed(
  () =>
    rangeFiltered.value.filter((l) => {
      const a = String(l.action_taken || '').toLowerCase()
      return a && !['pending', 'manual'].includes(a)
    }).length,
)
const lastTs = computed(() => {
  const arr = rangeFiltered.value.map(tsOf).filter(Boolean)
  return arr.length ? Math.max(...arr) : 0
})

const stripeEvents = computed(() => monitor.value.logs.map(tsOf))

function setRange(v: '24h' | '7d' | '30d'): void {
  store.setMonitorRange(v)
}
</script>

<template>
  <div class="monitor-status-hero" id="monitorStatusHero">
    <div class="msh-row-top">
      <div class="msh-left">
        <div class="msh-live" :data-running="enabled ? 'true' : 'false'">
          <span class="live-dot" />
          <span class="msh-live-text">{{ enabled ? '监控运行中' : '未启用' }}</span>
        </div>
        <div class="msh-stats">
          <div class="msh-stat">
            <div class="label">范围内事件</div>
            <div class="value">{{ formatNumber(total) }}</div>
          </div>
          <div class="msh-stat">
            <div class="label">已自动处理</div>
            <div class="value">{{ formatNumber(autoCount) }}</div>
          </div>
          <div class="msh-stat">
            <div class="label">最近事件</div>
            <div class="value">{{ lastTs ? relativeTime(lastTs) : '--' }}</div>
          </div>
        </div>
      </div>
      <div class="msh-right">
        <div class="msh-range range-switch" role="tablist">
          <button
            v-for="opt in RANGE_OPTIONS"
            :key="opt.value"
            type="button"
            class="range-item"
            :class="{ active: monitor.range === opt.value }"
            role="tab"
            :aria-selected="monitor.range === opt.value"
            @click="setRange(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>
    </div>
    <div class="msh-stripe">
      <EventStripe :events="stripeEvents" :range="monitor.range" :height="36" />
    </div>
  </div>
</template>
