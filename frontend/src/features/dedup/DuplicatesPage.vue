<script setup lang="ts">
// features/dedup/DuplicatesPage.vue —— 去重检测主页（重复清理 tab）
// 旧版蓝本：templates/pages/admin_dedup.html #page-duplicates + static/admin_dedup/src/pages/duplicates.js

import { onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import AsyncState from '@/components/AsyncState.vue'

import MediaHero from './components/MediaHero.vue'
import DedupTabSeg from './components/DedupTabSeg.vue'
import ProgressDock from './components/ProgressDock.vue'
import FilterBar from './components/FilterBar.vue'
import GroupGrid from './components/GroupGrid.vue'
import GroupDrawer from './components/GroupDrawer.vue'
import { useDedupStore } from './store'

import '@/styles/shared-base.css'
import './dedup.css'

const store = useDedupStore()
const { groups } = storeToRefs(store)

onMounted(() => {
  void store.loadGroups()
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
          <MediaHero />
          <DedupTabSeg />
        </div>

        <section id="page-duplicates" class="dedup-tab-panel" role="tabpanel">
          <FilterBar />

          <AsyncState
            :loading="groups.loading && !groups.items.length"
            :error="groups.error"
            loading-message="加载重复组…"
            :retry="() => store.loadGroups()"
          >
            <GroupGrid />
          </AsyncState>
        </section>
      </div>
    </main>

    <ProgressDock />
    <GroupDrawer />
  </div>
</template>
