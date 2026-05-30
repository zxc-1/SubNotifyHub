<script setup lang="ts">
// features/dedup/SettingsPage.vue —— 设置（dedup tab 3）：6 张卡 12 列网格
// 旧版蓝本：static/admin_dedup/src/pages/settings.js + templates/pages/admin_dedup.html #page-settings

import { onMounted } from 'vue'

import MediaHero from './components/MediaHero.vue'
import DedupTabSeg from './components/DedupTabSeg.vue'
import ProgressDock from './components/ProgressDock.vue'
import TemplatesGrid from './components/TemplatesGrid.vue'
import ScheduleCard from './components/ScheduleCard.vue'
import NotifyCard from './components/NotifyCard.vue'
import WhitelistTable from './components/WhitelistTable.vue'
import OperationsTable from './components/OperationsTable.vue'
import PendingTable from './components/PendingTable.vue'
import { useDedupStore } from './store'

import '@/styles/shared-base.css'
import './dedup.css'

const store = useDedupStore()

async function refreshAll(): Promise<void> {
  await Promise.allSettled([
    store.loadTemplates(),
    store.loadSchedule(),
    store.loadNotify(),
    store.loadWhitelist(),
    store.loadOperations(),
    store.loadPending(),
  ])
}

onMounted(() => {
  void refreshAll()
})
</script>

<template>
  <div class="legacy-page legacy-page-dedup">
    <MediaHero />
    <DedupTabSeg />

    <main class="dedup-page">
      <div class="dedup-inner">
        <section id="page-settings" class="dedup-tab-panel" role="tabpanel">
          <div class="settings-grid">
            <div class="cell col-6" id="settingsTemplates">
              <TemplatesGrid />
            </div>
            <div class="cell col-6" id="settingsSchedule">
              <ScheduleCard />
            </div>
            <div class="cell col-6" id="settingsNotify">
              <NotifyCard />
            </div>
            <div class="cell col-6" id="settingsWhitelist">
              <WhitelistTable />
            </div>
            <div class="cell col-12" id="settingsOperations">
              <OperationsTable />
            </div>
            <div class="cell col-12" id="settingsPending">
              <PendingTable />
            </div>
          </div>
        </section>
      </div>
    </main>

    <ProgressDock />
  </div>
</template>
