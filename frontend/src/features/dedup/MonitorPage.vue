<script setup lang="ts">
// features/dedup/MonitorPage.vue —— 入库监控（dedup tab 2）
// 旧版蓝本：static/admin_dedup/src/pages/monitor.js + templates/pages/admin_dedup.html #page-monitor

import { onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import ErrorCard from '@/components/ErrorCard.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import CardShell from '@/components/CardShell.vue'

import MediaNav from './components/MediaNav.vue'
import ProgressDock from './components/ProgressDock.vue'
import StatusHero from './components/StatusHero.vue'
import ConfigForm from './components/ConfigForm.vue'
import EventTimeline from './components/EventTimeline.vue'
import { useDedupStore } from './store'

import '@/styles/shared-base.css'
import './dedup.css'

const store = useDedupStore()
const { monitor } = storeToRefs(store)

async function reload(): Promise<void> {
  await Promise.all([store.loadMonitorConfig(), store.loadMonitorLogs()])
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
  <div class="legacy-page legacy-page-dedup">

    <main class="dedup-page">
      <div class="dedup-inner">
        <div class="page-head">
          <MediaNav />
        </div>
        <section id="page-monitor" class="dedup-tab-panel" role="tabpanel">
          <ErrorCard v-if="monitor.error" :message="monitor.error" :retry="reload" />

          <StatusHero />

          <div class="monitor-grid">
            <aside class="monitor-config" id="monitorConfig">
              <ConfigForm />
            </aside>
            <CardShell class="monitor-events" :body-padding="false">
              <template #title>
                <svg
                  width="16"
                  height="16"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                >
                  <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
                </svg>
                <span>事件时间轴</span>
              </template>
              <template #actions>
                <button
                  class="btn btn-ghost btn-sm"
                  id="monitorRefresh"
                  type="button"
                  @click="store.loadMonitorLogs()"
                >
                  刷新
                </button>
              </template>

              <LoadingCard
                v-if="monitor.loading && !monitor.logs.length"
                message="加载监控事件…"
              />
              <EventTimeline v-else />
            </CardShell>
          </div>
        </section>
      </div>
    </main>

    <ProgressDock />
  </div>
</template>

<style scoped>
/* 监控页双栏布局（原 dedup.css monitor 段 .monitor-grid 迁入，去 .legacy-page-dedup 前缀）。 */
.monitor-grid {
  display: grid;
  grid-template-columns: 360px 1fr;
  gap: 18px;
  align-items: start;
}
@media (max-width: 1024px) {
  .monitor-grid {
    grid-template-columns: 1fr;
  }
}
</style>
