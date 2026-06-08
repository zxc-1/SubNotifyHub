<script setup lang="ts">
// features/dedup/MonitorPage.vue —— 入库监控（dedup tab 2）
// 旧版蓝本：static/admin_dedup/src/pages/monitor.js + templates/pages/admin_dedup.html #page-monitor

import { onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import ErrorCard from '@/components/ErrorCard.vue'
import LoadingCard from '@/components/LoadingCard.vue'

import MediaHero from './components/MediaHero.vue'
import DedupTabSeg from './components/DedupTabSeg.vue'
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
})
</script>

<template>
  <div class="legacy-page legacy-page-dedup">
    <MediaHero />
    <DedupTabSeg />

    <main class="dedup-page">
      <div class="dedup-inner">
        <section id="page-monitor" class="dedup-tab-panel" role="tabpanel">
          <ErrorCard v-if="monitor.error" :message="monitor.error" :retry="reload" />

          <StatusHero />

          <div class="monitor-grid">
            <aside class="monitor-config" id="monitorConfig">
              <ConfigForm />
            </aside>
            <section class="dedup-card monitor-events">
              <div class="dedup-card-header">
                <div class="dedup-card-title">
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
                </div>
                <div class="dedup-card-actions">
                  <button
                    class="btn btn-ghost btn-sm"
                    id="monitorRefresh"
                    type="button"
                    @click="store.loadMonitorLogs()"
                  >
                    刷新
                  </button>
                </div>
              </div>
              <div class="dedup-card-body" style="padding: 0">
                <LoadingCard
                  v-if="monitor.loading && !monitor.logs.length"
                  message="加载监控事件…"
                />
                <EventTimeline v-else />
              </div>
            </section>
          </div>
        </section>
      </div>
    </main>

    <ProgressDock />
  </div>
</template>
