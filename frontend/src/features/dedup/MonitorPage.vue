<script setup lang="ts">
// features/dedup/MonitorPage.vue —— 入库监控
// 骨架：模块 tab（兼标题）+ 监控状态 / 刷新 / 设置 → 统计行 → 24 小时分布 → 待确认卡片 → 处理记录 → 设置抽屉。
// 三份数据各取各的：24 小时（统计 + 分布）、待确认（全部时间）、处理记录（所选范围）。页面上的操作只改监控记录，不动文件。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import MediaShell from '@/features/media/components/MediaShell.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import ProgressDock from './components/ProgressDock.vue'
import MonitorHistogram from './components/MonitorHistogram.vue'
import MonitorPendingCard, { type MonitorAction } from './components/MonitorPendingCard.vue'
import MonitorHistoryList from './components/MonitorHistoryList.vue'
import MonitorSettingsDrawer from './components/MonitorSettingsDrawer.vue'
import { useDedupStore } from './store'
import type { MonitorLog, MonitorLogRange } from './api'
import { formatNumber } from './utils'
import { monitorStats, strategyLabel, thresholdPoints } from './monitorView'

// ProgressDock（扫描进度浮岛）仍用 legacy 原子样式
import '@/styles/shared-base.css'
import './dedup.css'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { monitor, media } = storeToRefs(store)

const settingsOpen = ref(false)
const busyId = ref<string | null>(null)

const RANGES: Array<{ value: MonitorLogRange; label: string }> = [
  { value: '24h', label: '24 小时' },
  { value: '7d', label: '7 天' },
  { value: '30d', label: '30 天' },
]
const rangeLabel = computed(() => RANGES.find((r) => r.value === monitor.value.range)?.label ?? '')

const cfg = computed(() => monitor.value.config)
const stats = computed(() => monitorStats(monitor.value.day, monitor.value.pending.total))
const state = computed(() => {
  if (monitor.value.configError && !cfg.value) return { text: '读取监控设置失败', tone: 'tone-err' }
  if (!cfg.value) return null
  return cfg.value.enabled ? { text: '监控已开启', tone: 'tone-ok' } : { text: '监控已关闭', tone: '' }
})
const strategy = computed(() => cfg.value?.strategy ?? 'notify')
// 其他策略不产生「仅通知」，恒为 0 的格子只占地方；切换策略前留下的记录仍照常显示
const showNotified = computed(() => cfg.value?.strategy === 'notify' || stats.value.notified > 0)
const num = (n: number) => (monitor.value.loaded ? formatNumber(n) : '—')
const pendingTruncated = computed(() => monitor.value.pending.total > monitor.value.pending.items.length)
const historyTruncated = computed(() => monitor.value.history.total > monitor.value.history.items.length)

async function reload(): Promise<void> {
  await Promise.all([store.loadMonitorConfig(), store.loadMonitorLogs()])
}

const DONE_TEXT: Record<MonitorAction, string> = {
  keep_new: '已记为保留新版',
  keep_old: '已记为保留旧版',
  merge: '已记为同一作品的两个版本',
  ignore: '已忽略这条记录',
}

async function onAction(log: MonitorLog, action: MonitorAction): Promise<void> {
  if (busyId.value) return
  if (action === 'ignore') {
    const ok = await confirm({
      title: '忽略这条记录？',
      message: '只把这条记录标为「已忽略」，不会移动或删除文件。',
      okText: '忽略',
    })
    if (!ok) return
  }
  busyId.value = log.log_id
  try {
    const r = await store.applyMonitorAction(log.log_id, action)
    if (r.ok) toast.success(DONE_TEXT[action])
    else toast.error(`操作失败：${r.detail ?? ''}`)
  } finally {
    busyId.value = null
  }
}

onMounted(() => {
  void reload()
  // 本页也挂了 ProgressDock，需与 DuplicatesPage 一致恢复活跃扫描的实时更新。
  void store.refreshActiveScan()
})
onBeforeUnmount(() => {
  store.stopScanPolling()
})
</script>

<template>
  <main class="m-page dedup-monitor">
    <div class="m-page-inner">
      <MediaShell>
        <template #actions>
          <span v-if="state" class="mon-state m-status" :class="state.tone">{{ state.text }}</span>
          <button id="monitorRefresh" type="button" class="m-btn m-btn-ghost mon-icon-btn" aria-label="刷新监控记录" title="刷新" @click="reload">
            <Icon name="refresh" :size="16" />
          </button>
          <button type="button" class="m-btn m-btn-glass" @click="settingsOpen = true"><Icon name="settings" :size="15" />监控设置</button>
        </template>
        <template #stats>
          <div class="m-stats" aria-label="入库监控统计">
            <div class="m-stat">
              <b class="m-stat-value m-num">{{ num(stats.duplicates) }}</b>
              <span class="m-stat-label">24 小时内入库重复</span>
            </div>
            <div class="m-stat is-hero">
              <b class="m-stat-value m-num">{{ num(stats.pending) }}</b>
              <span class="m-stat-label">待你确认</span>
            </div>
            <div class="m-stat">
              <b class="m-stat-value m-num">{{ num(stats.handled) }}</b>
              <span class="m-stat-label">已处理</span>
            </div>
            <div v-if="showNotified" class="m-stat">
              <b class="m-stat-value m-num">{{ num(stats.notified) }}</b>
              <span class="m-stat-label">仅通知</span>
            </div>
            <div class="m-stat">
              <b class="m-stat-value m-num">{{ num(stats.ignored) }}</b>
              <span class="m-stat-label">已忽略</span>
            </div>
            <p v-if="cfg" class="m-stats-meta">
              策略 <b>{{ strategyLabel(strategy) }}</b><template v-if="strategy === 'notify'"> · 推荐阈值 <b>{{ thresholdPoints(cfg.score_threshold) }}</b></template><br />只在 Emby 新入库时触发 · 不移动任何文件
            </p>
          </div>
        </template>
      </MediaShell>

      <section v-if="cfg && !cfg.enabled" class="mon-off m-card" aria-label="入库监控没有开启">
        <span class="mon-off-icon" aria-hidden="true"><Icon name="shield" :size="20" /></span>
        <div class="mon-off-text">
          <h3>入库监控没有开启</h3>
          <p>开启后，Emby 每入库一个新文件，就检查它是否与库里已有的版本重复。只记录、提醒，不会移动或删除文件。</p>
        </div>
        <button type="button" class="m-btn m-btn-primary" @click="settingsOpen = true">打开监控设置</button>
      </section>

      <ErrorCard v-if="monitor.error" :message="monitor.error" :retry="() => store.loadMonitorLogs()" />
      <LoadingCard v-if="monitor.loading && !monitor.loaded" message="加载监控记录…" />
      <template v-else>
        <MonitorHistogram :logs="monitor.day.items" :total="monitor.day.total" :partial="stats.partial" />

        <h2 class="m-section-title">待确认<span class="m-count m-num">{{ formatNumber(monitor.pending.total) }}</span></h2>
        <p class="mon-lede">这里的选择只更新监控记录，不会移动或删除文件。要释放空间，到 <RouterLink to="/admin/dedup">重复清理</RouterLink> 里清理。</p>
        <div v-if="monitor.pending.items.length" class="mon-pgrid">
          <MonitorPendingCard
            v-for="log in monitor.pending.items"
            :key="log.log_id"
            :log="log"
            :media="media"
            :busy="busyId === log.log_id"
            :locked="!!busyId"
            @action="(a) => onAction(log, a)"
          />
        </div>
        <p v-else class="mon-empty m-card">
          <template v-if="strategy === 'pending'">没有待确认的记录。新入库发现重复时会出现在这里。</template>
          <template v-else>没有待确认的记录。当前策略是「{{ strategyLabel(strategy) }}」，新的重复不会进入待确认。</template>
        </p>
        <p v-if="pendingTruncated" class="mon-more">只显示最近 {{ monitor.pending.items.length }} 条，共 {{ formatNumber(monitor.pending.total) }} 条。</p>

        <div class="mon-section-head">
          <h2 class="m-section-title">处理记录<span class="m-count m-num">{{ formatNumber(monitor.history.total) }}</span></h2>
          <div class="mon-range m-seg is-sm" role="group" aria-label="处理记录时间范围">
            <button
              v-for="r in RANGES"
              :key="r.value"
              type="button"
              :data-range="r.value"
              :class="{ 'is-active': monitor.range === r.value }"
              :aria-pressed="monitor.range === r.value"
              @click="store.setMonitorRange(r.value)"
            >
              {{ r.label }}
            </button>
          </div>
        </div>
        <MonitorHistoryList v-if="monitor.history.items.length" :logs="monitor.history.items" :media="media" :loading="monitor.historyLoading" />
        <p v-else class="mon-empty m-card">{{ monitor.historyLoading ? '加载中…' : `最近 ${rangeLabel}没有处理记录。` }}</p>
        <p v-if="historyTruncated" class="mon-more">只显示最近 {{ monitor.history.items.length }} 条，共 {{ formatNumber(monitor.history.total) }} 条。</p>
      </template>
    </div>

    <MonitorSettingsDrawer :open="settingsOpen" @close="settingsOpen = false" />
    <ProgressDock />
  </main>
</template>

<style scoped>
.mon-state {
  margin-right: 4px;
}
.m-btn.m-btn.mon-icon-btn {
  width: 36px;
  padding: 0;
  justify-content: center;
}
.mon-off {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 18px;
  padding: 16px 18px;
}
.mon-off-icon {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: var(--accent-2);
  background: color-mix(in srgb, var(--accent-2) 12%, transparent);
  box-shadow: 0 0 18px -6px var(--accent-2);
}
.mon-off-text {
  flex: 1;
  min-width: 0;
}
.mon-off-text h3 {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}
.mon-off-text p {
  margin-top: 3px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.mon-lede {
  margin: -4px 0 14px;
  max-width: 760px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.mon-lede a {
  color: var(--m-text-2);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.mon-lede a:hover {
  color: var(--m-text);
}
.mon-pgrid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.mon-empty {
  padding: 22px 18px;
  font-size: var(--fs-sm);
  text-align: center;
  color: var(--m-text-3);
}
.mon-more {
  margin-top: 10px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
/* 分区标题与范围切换同一行：外边距挪到行上，标题自身不再带 */
.mon-section-head {
  display: flex;
  align-items: center;
  gap: 14px;
  margin: 30px 0 12px;
}
.mon-section-head .m-section-title {
  flex: 1;
  min-width: 0;
  margin: 0;
}
@media (max-width: 1024px) {
  .mon-pgrid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 768px) {
  .mon-state {
    display: none;
  }
  .mon-off {
    flex-wrap: wrap;
  }
  .mon-off .m-btn {
    width: 100%;
  }
}
</style>
