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

    <main class="dedup-page">
      <div class="dedup-inner">
        <div class="page-head">
          <MediaHero />
          <DedupTabSeg />
        </div>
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

<style scoped>
/* 设置页 12 列网格（原 dedup.css settings 段 .settings-grid / .cell / .col-* 迁入，去 .legacy-page-dedup 前缀）。 */
.settings-grid {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: 18px;
}
.settings-grid .cell {
  min-width: 0;
  display: flex;
}
/* 卡片根填满单元格宽度；配合下方 :deep 让 CardShell 外壳填满被高卡片撑起的行高，
   消除矮卡（定时任务/通知）底部到下一行之间的残余空白，使各行间距统一为 gap。 */
.settings-grid .cell > * {
  flex: 1 1 auto;
  min-width: 0;
}
.settings-grid .cell :deep(.dedup-card) {
  height: 100%;
}
.settings-grid .col-6 {
  grid-column: span 6;
}
.settings-grid .col-12 {
  grid-column: span 12;
}
@media (max-width: 1024px) {
  .settings-grid .col-6 {
    grid-column: span 12;
  }
}
</style>
