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

<style scoped>
/* 监控状态条私有样式（原 dedup.css monitor 段 .monitor-status-hero / .msh-* 迁入，去 .legacy-page-dedup 前缀）。
   @keyframes livePulse 留全局 dedup.css（hero 段顶部），.msh-live[data-running] .live-dot 引用。 */
.monitor-status-hero {
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 18px 22px;
  margin-bottom: 18px;
  box-shadow: var(--shadow-sm);
}
.monitor-status-hero .msh-row-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}
.monitor-status-hero .msh-left {
  display: flex;
  align-items: center;
  gap: 22px;
  flex-wrap: wrap;
}
.msh-live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  background: rgba(100, 116, 139, 0.12);
  border: 1px solid rgba(100, 116, 139, 0.3);
  border-radius: var(--radius-pill);
  color: var(--state-idle, #64748b);
  font-size: var(--fs-base);
  font-weight: 600;
  letter-spacing: 0.4px;
}
.msh-live .live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle, #64748b);
}
.msh-live[data-running='true'] {
  color: var(--state-success);
  background: rgba(34, 197, 94, 0.12);
  border-color: rgba(34, 197, 94, 0.32);
}
.msh-live[data-running='true'] .live-dot {
  background: var(--state-success);
  box-shadow: 0 0 8px rgba(34, 197, 94, 0.6);
  animation: livePulse 1.6s ease-in-out infinite;
}
.msh-stats {
  display: flex;
  gap: 22px;
}
.msh-stat .label {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--faint);
  letter-spacing: 0.5px;
  text-transform: uppercase;
}
.msh-stat .value {
  font-size: 18px;
  font-weight: 600;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  margin-top: 2px;
}
.msh-right {
  flex-shrink: 0;
}
.msh-stripe {
  position: relative;
  width: 100%;
  min-height: 56px;
}
</style>
